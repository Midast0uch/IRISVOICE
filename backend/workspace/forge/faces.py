"""Track Manifold original IDs and face IDs through transformed boolean operands."""
import numpy as np


def primitive(solid, name, op):
    mesh = solid.to_mesh()
    xyz = mesh.vert_properties[:, :3][mesh.tri_verts]
    normal = np.cross(xyz[:, 1] - xyz[:, 0], xyz[:, 2] - xyz[:, 0])
    axis = np.abs(normal).argmax(axis=1)
    labels = {}
    for i, face in enumerate(mesh.face_id):
        if face in labels:
            continue
        k = axis[i]
        label = "side"
        if op == "box" or (op != "sphere" and k == 2 and not normal[i, :2].any()):
            label = (("left", "right"), ("front", "back"), ("bottom", "top"))[k][int(normal[i,k] > 0)]
        labels[face] = name + "." + label
    return {solid.original_id(): labels}


def groups(mesh, origins):
    """For each selectable face return contiguous triangle ranges in preview order."""
    out = {}
    ids = mesh.face_id
    runs = mesh.run_index
    for i, original in enumerate(mesh.run_original_id):
        labels = origins.get(original, {})
        for t in range(runs[i] // 3, runs[i+1] // 3):
            name = labels if isinstance(labels, str) else labels.get(ids[t], "cut")
            spans = out.setdefault(name, [])
            if spans and sum(spans[-1]) == t:
                spans[-1][1] += 1
            else:
                spans.append([t, 1])
    return out
