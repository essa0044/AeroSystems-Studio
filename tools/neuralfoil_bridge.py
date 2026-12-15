"""Generate a Studio-owned JSON bridge from the optional upstream NeuralFoil package.

Usage: python tools/neuralfoil_bridge.py airfoil.dat output.json
Install neuralfoil separately; it is not a Studio runtime dependency.
"""
import hashlib
import importlib.metadata
import json
from pathlib import Path
import sys

import neuralfoil as nf
import numpy as np

source, destination = map(Path, sys.argv[1:3])
angles = np.arange(-4., 11., 1.)
result = nf.get_aero_from_dat_file(source, alpha=angles, Re=200000, n_crit=9,
                                   xtr_upper=1., xtr_lower=1., model_size="xlarge")
keys = ("CL", "CD", "CM", "Top_Xtr", "Bot_Xtr", "analysis_confidence")
rows = [{"alpha_deg": float(alpha), **{k: float(result[k][i]) for k in keys}}
        for i, alpha in enumerate(angles)]
data = {"format": "aerostudio.neuralfoil.v1", "neuralfoil_version": importlib.metadata.version("neuralfoil"),
        "aerosandbox_version": importlib.metadata.version("aerosandbox"), "model_size": "xlarge",
        "airfoil": source.stem, "geometry_sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
        "reynolds": 200000, "n_crit": 9, "xtr_upper": 1., "xtr_lower": 1.,
        "rows": rows}
destination.write_text(json.dumps(data, indent=2, allow_nan=False) + "\n", encoding="utf-8")
