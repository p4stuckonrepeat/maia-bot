"""Reproduce the failed capped fit's gradients and rank margins without retraining."""
import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
import torch

from research.v7_counterfactual_fit import CounterfactualFit, describe, weights_for_pairs

def load(cache,part):
    return [dict(r) for p in sorted(cache.glob(part+"-*.pt"))
            for r in torch.load(p,weights_only=True,map_location="cpu")["rows"]]

def matrix(rows,model):
    entries=[describe(r) for r in rows]
    n=len(rows); m=max(len(z) for z,*_ in entries)
    coef=model.coef
    z=torch.full((n,m),float("-inf"))
    x=torch.zeros((n,m,len(coef)))
    pair=torch.zeros((n,m))
    y=torch.tensor([r["y"] for r in rows])
    for j,(scores,raw,mask,cf) in enumerate(entries):
        k=len(scores)
        z[j,:k]=scores
        x[j,:k,0]=mask
        x[j,:k,1:]=(((raw-model.center)/model.scale).clamp(-4,4)*mask[:,None])
        pair[j,:k]=weights_for_pairs(cf,mask,int(y[j]))
    return z,x,pair,y

def gradients(rows,model,points):
    z,x,pair,y=matrix(rows,model)
    i,j=torch.where(pair>0)
    weights=pair[i,j]
    if not len(weights):raise ValueError("no prior objective labels")
    report={}
    for name,p in points.items():
        w=p.detach().clone().requires_grad_()
        raw=x@w
        z1=z+model.cap*torch.tanh(raw/model.cap)
        ce=torch.nn.functional.cross_entropy(z1,y)
        fold=(torch.nn.functional.softplus(z1[i,j]-z1[i,y[i]])*weights).sum()/weights.sum()
        ridge=.10*w.square().sum()
        # Separate gradient norms, same scaling used in the original closure.
        gs=[torch.autograd.grad(loss,w,retain_graph=True)[0].detach() for loss in (ce,.25*fold,ridge)]
        nom=[float(g.norm()) for g in gs]
        cos=lambda a,b:float((a@b)/(a.norm()*b.norm())) if a.norm()*b.norm()>0 else None
        pred=torch.isfinite(z)&x[:,:,0].bool()
        sensitivity=(1-torch.tanh(raw[pred]/model.cap).square()).detach()
        directional=(gs[0]@gs[1]).item()
        report[name]={"ce":float(ce.detach()),"weighted_pair":.25*float(fold.detach()),
            "ridge":float(ridge.detach()),"ce_gradient_l2":nom[0],"scaled_pair_gradient_l2":nom[1],
            "ridge_gradient_l2":nom[2],"ce_vs_pair_cosine":cos(gs[0],gs[1]),
            "pair_gradient_to_ce_norm":nom[1]/nom[0] if nom[0] else None,
            "ce_pair_dot":directional,"ce_plus_ridge_l2":float((gs[0]+gs[2]).norm()),
            "all_terms_l2":float(sum(gs).norm()),"mean_tanh_derivative":float(sensitivity.mean()),
            "fraction_derivative_below_half":float((sensitivity<.5).float().mean()),
            "coef_norm":float(w.detach().norm())}
    return report,{"rows":len(rows),"searched_rows":int(x[:,:,0].any(1).sum()),
            "actual_shortlisted":int(x[range(len(y)),y,0].sum()),"weighted_rows":int(pair.any(1).sum()),
            "weighted_pairs":int((pair>0).sum()),"weighted_sum":float(pair.sum())}

def rank_graph(rows,fit1,fit2):
    vals=[]
    old_active=found=oracle_flippable=oracle_truth_reachable=oracle_truth_missed=0
    with torch.no_grad():
        for r in rows:
            a,b=fit1(r),fit2(r)
            selected=r["cf_mask"]
            old_active+=int(selected.any());found+=int(selected[int(r["y"])])
            if len(a)<2:continue
            u,v=torch.topk(a,2).indices.tolist()
            if selected.any():
                z=r["z"]; incumbent=int(z.argmax())
                swing=z+fit1.cap*selected.float()-(z[incumbent]-fit1.cap*float(selected[incumbent]))
                swing[incumbent]=float("-inf")
                oracle_flippable+=int(swing.max()>0.)
                y=int(r["y"])
                if y!=incumbent:
                    oracle_truth_missed+=1
                    # Upper bound, not a realizable shared-weight choice.
                    best_others=z-fit1.cap*selected.float()
                    best_others[y]=float("-inf")
                    oracle_truth_reachable+=int(z[y]+fit1.cap*float(selected[y])>best_others.max())
            delta=b-a
            vals.append((float(a[u]-a[v]),float(delta.max()-delta.min()),float(delta.abs().max()),
                         float(delta[v]-delta[u]),int(b.argmax()!=a.argmax()),float(r["cf_mask"].any()),
                         float((a.softmax(0)-b.softmax(0)).abs().sum()/2),
                         float((a-r["z"]).abs().max()),float((b-r["z"]).abs().max())))
    x=np.array(vals); active=x[x[:,5]>0]
    q=lambda vals:dict(zip(("median","p90","max"),map(float,np.quantile(vals,[.5,.9,1]))))
    return {"rows":len(rows),"searched_rows":old_active,"actual_shortlisted":found,
        "top1_disagreements":int(x[:,4].sum()),"mean_tv":float(x[:,6].mean()),
        "cap_only_oracle_raw_winner_flippable":oracle_flippable,
        "cap_only_oracle_truth_reachable_on_misses":oracle_truth_reachable,
        "active_raw_misses":oracle_truth_missed,
        "active_mean_tv":float(active[:,6].mean()),"active_old_margin":q(active[:,0]),
        "active_targeted_objective_logit_shift_max_per_board":q(active[:,2]),
        "active_pairwise_shift_range":q(active[:,1]),
        "active_top2_shift_toward_challenger":q(active[:,3]),
        "active_margin_exceeds_any_observed_relative_shift":int((active[:,0]>active[:,1]).sum()),
        "active_margin_le_actual_shift_range":int((active[:,0]<=active[:,1]).sum()),
        "active_likelihood_max_abs_residual":q(active[:,7]),
        "active_targeted_max_abs_residual":q(active[:,8]),
        "cap":fit1.cap,"old_fit_has_explicit_KL_distillation_term":False}

def main():
    q=argparse.ArgumentParser(description=__doc__)
    for n in ("cache","likelihood","targeted","output"):
        q.add_argument("--"+n,type=Path,required=True)
    a=q.parse_args()
    torch.set_num_threads(1)
    l,t=(CounterfactualFit.load(x) for x in (a.likelihood,a.targeted))
    den,g=gradients(load(a.cache,"fit"),l,{"zero":torch.zeros_like(l.coef),
        "likelihood_solution":l.coef,"targeted_solution":t.coef})
    d={"gradient_snapshot":den,"prior_fit_support":g,
       "prior_screen_rank_graph":rank_graph(load(a.cache,"screen"),l,t),
       "prior_model_sha256":{n:hashlib.sha256(getattr(a,n).read_bytes()).hexdigest() for n in ("likelihood","targeted")}}
    with a.output.open("x") as f:json.dump(d,f,indent=2,allow_nan=False);f.write("\n")
    print(json.dumps(d,indent=2,allow_nan=False))
if __name__=="__main__":main()
