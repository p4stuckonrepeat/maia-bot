# Caruana Bullet

The standard Bullet practice preset samples the softmax over all legal moves
from `bullet/caruana/net.onnx`. A shared neural network scores each move
using two hidden layers of 96 and 48 units with ReLU activations. The
training objective is to predict Caruana’s actual move. There are no
teacher scores, pretrained weights, opening book lookups or search calls
in this selector. The existing pace model still controls timing.

The inputs are hand-designed chess features. They describe piece counts,
source and destination squares, exchanges, attacks, defenders, king proximity,
checks, mate, recent moves and the clock before the decision. Missing clocks
use interpolated median training clock fractions at ten-ply intervals,
pooling plies from 100 onward. Only the last four plies enter directly.
The network has no recurrent state or explicit long-term planner.

The service loads both networks so it can also serve rapid. Both have the
relative name `caruana/net.onnx` within their respective directories.
The API returns `policy_family=bullet-mlp-v1` for the scratch network.
Tal and non-Bullet presets retain their previous behavior. Custom ratings
and session modes remain on their own backend.

## Training

The public Chess.com archives yielded 2,234 standard 60+0 games. We retained
2,230 with usable decisions. Positions with only one legal move are excluded.
The split uses SHA-256 of the numeric game ID modulo ten. Bucket zero is
test, one is validation and all others are training. Openings can recur across
splits. The validation loss selects the checkpoint.

| Split | Games | Decisions |
| --- | ---: | ---: |
| Training | 1,805 | 78,227 |
| Validation | 203 | 9,011 |
| Test | 222 | 9,572 |

To rebuild from this directory, install python-chess, NumPy, CPU PyTorch
2.8 and ONNX 1.17. Use fresh scratch directories. The public archives change
over time, so future runs may use different games.

```sh
mkdir -p /tmp/bullet-data/features
python fetch_bullet.py /tmp/bullet-data/games
python prepare_bullet.py /tmp/bullet-data/games /tmp/bullet-data/features
python train_bullet.py /tmp/bullet-data/features bullet/caruana/net.onnx
```

The service only needs the exported model and ONNX Runtime. Refresh the
model entry in SHA256SUMS after retraining. Keep game archives and cached
feature shards outside the repository.

## Results and limitations

Run `python evaluate_bullet.py /tmp/bullet-data/features bullet/caruana/net.onnx`
with the training dependencies and ONNX Runtime. On the original 9,572
test decisions the exported model had mean log loss 2.04653. Its most
likely move matched the recorded move 37.60% of the time. Sampling from
the distribution gives an expected match of 25.68%, compared with 4.91%
for uniform legal choices.

In a separate spot check of one position per test game from ply 16 onward,
the previous network with book blending matched 60.8% by top choice and
the new network matched 38.3%. The old network's training overlap is
unknown. This comparison excludes the previous selector's final sampling
adjustments. In 24 seeded self-play games, 23 ended in mate and one in
insufficient material. Some games featured early king walks and missed
attacks on queens. These checks do not establish GM strength or style fidelity.
