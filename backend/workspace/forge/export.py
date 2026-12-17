"""Serialize evaluated millimetre geometry. glTF uses metres and Y up."""
import numpy as np


def encode(mesh, fmt):
    import trimesh
    xyz = mesh.vert_properties[:, :3].astype(float)
    if fmt == "glb":
        xyz = xyz[:, [0, 2, 1]] * [.001, .001, -.001]
    part = trimesh.Trimesh(vertices=xyz, faces=mesh.tri_verts, process=False)
    if fmt == "svg":
        mid = float(part.bounds[:, 2].mean())
        section = part.section(plane_origin=[0, 0, mid], plane_normal=[0, 0, 1])
        if section is None:
            raise ValueError("no material at the mid-plane")
        x, y, _ = part.bounds[0]
        w, h, _ = part.extents
        paths = "".join("M" + "L".join(f"{a:.6f},{-b:.6f}" for a,b,_ in line) + "Z"
                        for line in section.discrete)
        return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}mm" height="{h}mm" '
                f'viewBox="{x} {-y-h} {w} {h}"><path fill-rule="evenodd" d="{paths}"/></svg>').encode()
    if fmt not in ("glb", "stl", "obj", "3mf"):
        raise ValueError("format must be glb, stl, obj, 3mf or svg")
    data = part.export(file_type=fmt)
    return data.encode() if isinstance(data, str) else data
