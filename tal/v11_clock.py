"""Clock allocation for the extension API. All clock units are milliseconds."""
import math

def allocate(board, clock, noise=1.):
    remaining=max(0.,(clock['remaining_ms']-clock.get('age_ms',0))/1000)
    increment=clock['increment_ms']/1000
    moves_left=max(12.,50.-board.fullmove_number)
    reserve=max(.25,min(2.,remaining*.015))
    usable=max(0.,remaining-reserve)
    fair=usable/moves_left+.8*increment
    legal=list(board.legal_moves)
    forcing=sum(board.is_capture(m) or board.gives_check(m) for m in legal)/max(1,len(legal))
    complexity=min(1.,len(legal)/60+forcing)
    target=fair*(.4+1.6*complexity)*noise
    stall=min(usable*.25,fair*3)
    return {'remaining_seconds':remaining,'increment_seconds':increment,'moves_left':moves_left,
            'reserve_seconds':reserve,'fair_share_seconds':fair,'complexity':complexity,
            'target_seconds':target,'budget_seconds':min(stall,target),'stall_seconds':stall}
