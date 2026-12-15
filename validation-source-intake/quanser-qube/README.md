# Quanser QUBE-Servo measured recording

Steven Dahdah and James Richard Forbes, [Closed-Loop Koopman Operator Approximation](https://arxiv.org/abs/2303.15318). Source: [DECAR experimental archive at 0b64a62](https://github.com/decargroup/closed_loop_koopman/tree/0b64a62e7f302441ce3580143a44d9d87c83532c/dataset/controller_20230828). The archive's [MIT license](LICENSE) is included.

`response-first-128.csv` preserves the header and first 128 measured rows of
`qube_20230828T150615_434_696_394.csv`, written with LF line endings. There
are nine numeric columns and the sample clock starts at 0 s, steps by
2 ms and ends at 0.254 s. Full upstream CSV SHA-256:
`706189b4ca1be5595071db23dbf694e91f46fd7bd6c493a189bf68a559179d98`.

This demonstrates a real Quanser hardware recording and a CSV layout
for an importer test. It was captured using [the authors' Quanser HIL SDK
logger](https://github.com/decargroup/quanser_qube), **not** exported by
QUARC File Write. It does not establish QUARC MAT, text or CSV compatibility
and is not in the runtime registry.
