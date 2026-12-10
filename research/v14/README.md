# V14 whole-sequence personalization pilot

Actual neural optimization on the same frozen DSC foundation and game-separated, explicitly event-labeled Blitz/Rapid cohorts as v13. No Bullet labels were invented. Event categories are not exact historical clocks.

The training sampler now keeps whole nine-own-decision blocks. The loss adds worst-window penalties over 3/5/7-decision windows to the existing human CE and frozen-teacher preservation objective. Rank4 adapters, lr2e-4, fixed seed120012, sampler120013, max48 updates/150 training seconds. The loss gradient and rejection of partial blocks were executed successfully. Actual run:48 updates,123.73 training seconds; baseline/final inference additional. PyTorch2.15 CPU, not the production2.8 runtime.

Result: failed development gate. Blitz exact47/81 unchanged, Rapid13/18 unchanged. Blitz3/5/7 exact windows remain13/63,2/45,0/27. Rapid remains6/14,3/10,1/6. NLL Blitz1.161088→1.161147; Rapid0.743487→0.743295. No drastic or statistically established gain, Elo result or autonomous planning evidence. Histories remain teacher-forced; overlapping windows are not independent games. Data remain small (39/8 training games,9/2 validation games); upstream foundation overlap unknown.

No new qualification labels were consumed. Live v13, Hikaru, search schedules and extension were not modified. No adapter was selected or deployed. A research-resume checkpoint exists locally; source and exact aggregate results are retained here. No background job remains.

Reproduce with existing dependencies and pinned checkpoint:

`python -m research.v14.train_personalized --checkpoint /path/to/dsc-150m-v1.safetensors --output research/v14/sequence-v1 --steps 48 --max-seconds 150`
