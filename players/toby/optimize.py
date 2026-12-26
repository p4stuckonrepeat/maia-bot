"""Select ONNX Runtime's int8 activation kernel for Toby's existing 8-bit weights."""
from pathlib import Path
import sys

import onnx


def optimize(source, target):
    model = onnx.load(source)
    count = 0
    for node in model.graph.node:
        if node.domain != "com.microsoft" or node.op_type != "MatMulNBits":
            continue
        attributes = {a.name: a.i for a in node.attribute}
        if attributes.get("bits") != 8 or "accuracy_level" in attributes:
            raise ValueError(f"Unexpected Toby quantization in {node.name}")
        # ORT level 4 allows dynamic int8 activations on supported CPUs.
        # Keep the original blocks and scales, and leave the heads alone.
        node.attribute.append(onnx.helper.make_attribute("accuracy_level", 4))
        count += 1
    if count != 155:
        raise ValueError(f"Unexpected Toby body ({count} projections)")
    onnx.save(model, target)


if __name__ == "__main__":
    optimize(Path(sys.argv[1]), Path(sys.argv[2]))
