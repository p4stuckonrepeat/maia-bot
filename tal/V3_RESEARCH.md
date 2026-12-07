# Tal v3 research protocol
Offline historical imitation and standalone simulated-game evaluation only. No API promotion.
- Corpus audit: Tal, Alekhine, Bronstein, Shirov; verify availability, duplicate filtering and annotation counts. Nezhmetdinov is not listed in the checked PGN Mentor player index; obtain a separately verified dataset before adding him.
- Annotation training requires an authorized annotated PGN; no copyrighted book prose is copied or scraped.
- Full-game audit: compare seeded standalone simulations against historical Tal motif distributions. Motifs are proxies; report counts, not arbitrary weighted authenticity scores.
- Player embeddings and internal transformer low-rank adaptation: exploratory transfer experiment from the v2.1 reference, then Tal specialization; fixed rating conditioning does not establish disentanglement.
- Alternative model experiments evaluate DSC 79M (https://github.com/ChessDS/chessds-dsc) and Otter (https://github.com/PeargentLabs/otter-chess). Published benchmarks are not Tal-specific; avoid cross-dataset accuracy comparisons. Historical pretraining overlap is unknown.
- Reference research: https://arxiv.org/abs/2606.25176 and https://arxiv.org/abs/2608.05206
- Use historical game-level splits and report uncertainty; no automatic replacement of existing checkpoints.
