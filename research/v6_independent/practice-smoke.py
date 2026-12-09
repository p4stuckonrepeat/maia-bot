"""End-to-end smoke of the real local practice CLI with pinned readout."""
import argparse, json, os, subprocess, sys
from pathlib import Path
import chess
import chess.pgn

def run(root,head,arm,color,name):
    pgn=root/(name+".pgn")
    cmd=[sys.executable,"-m","research.v6_independent.experimental_opponent","practice","--checkpoint",str(root/"dsc"/"dsc-150m-v1.safetensors"),"--arm",arm,"--color",color,"--pgn",str(pgn)]
    if arm!="native":cmd+=["--head",str(head)]
    # Only use a self-contained game. For a Black human, Tal plays
    # the first move; for White, test SAN, invalid input and a reply.
    inp="not-a-move\ne4\nresign\n" if color=="white" else "not-a-move\nresign\n"
    r=subprocess.run(cmd,input=inp,text=True,capture_output=True,timeout=180,check=True)
    if "Illegal move. Try again." not in r.stdout or "Tal:" not in r.stdout:raise AssertionError("CLI did not exercise expected path")
    with pgn.open() as f:g=chess.pgn.read_game(f)
    if g is None or g.errors:raise AssertionError("invalid PGN")
    b=g.board();moves=list(g.mainline_moves())
    if b.fen()!=chess.STARTING_FEN:raise AssertionError("nonstandard start")
    for m in moves:
        if m not in b.legal_moves:raise AssertionError("illegal game")
        b.push(m)
    expected="0-1" if color=="white" else "1-0"
    if g.headers["Result"]!=expected or g.headers["Termination"]!="resignation":raise AssertionError("bad result")
    if len(moves)!=(2 if color=="white" else 1):raise AssertionError("unexpected move count")
    return [m.uci() for m in moves]

def main():
    q=argparse.ArgumentParser();q.add_argument("--root",type=Path,required=True);q.add_argument("--head",type=Path,required=True)
    a=q.parse_args();rows=[]
    for arm in ("native","geometry","latent"):
        for color in ("white","black"):
            m=run(a.root,a.head,arm,color,f"{arm}-{color}")
            rows.append({"arm":arm,"human_color":color,"legal_plies":len(m),"result":"resignation","status":"passed"})
        if run(a.root,a.head,arm,"white",f"{arm}-repeat")!=run(a.root,a.head,arm,"white",f"{arm}-repeat-2"):raise AssertionError("nondeterministic practice")
    report={"scope":"local CLI smoke, not playing-strength qualification","tests":rows,"repeatability":"all 3 arms passed","note":"No online game input or server; tests use pinned actual model and readouts."}
    (a.root/"smoke-report.json").write_text(json.dumps(report,indent=2)+"\n")
    print(json.dumps(report,indent=2),flush=True)

if __name__=="__main__":main()
