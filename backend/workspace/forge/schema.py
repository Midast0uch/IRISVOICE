"""The board editor and cad_generate share this JSON schema."""
OPS = ("box", "cylinder", "cone", "sphere", "extrude", "revolve", "text",
       "union", "difference", "intersection", "hull", "translate", "scale", "mirror",
       "rotate", "pattern_linear", "pattern_polar", "split", "ref")
NODE = {
    "type": "object", "required": ["op"],
    "properties": {"op": {"type": "string", "enum": list(OPS)}},
    "description": (
        "box size:[x,y,z], cylinder radius,height, cone radius,top_radius,height, sphere radius. "
        "Set center:true to center primitives. extrude points:[[x,y],...] height, revolve points "
        "in radius,z, text text,size,height. Boolean operations or hull take of:[nodes]. "
        "translate/scale/mirror/rotate take by:[x,y,z] and of:node. Degrees, Z up. "
        "pattern_linear step:[x,y,z] or pattern_polar angle per copy with count and of:node. "
        "split plane:[nx,ny,nz,distance],keep:above/below,of:node. ref part:name. "
        "Numbers can be expressions such as $width - 2*$wall."
    ),
}
PROGRAM = {
    "type": "object", "required": ["forge", "parts"], "additionalProperties": False,
    "properties": {
        "forge": {"type": "integer", "enum": [1]},
        "units": {"type": "string", "enum": ["mm"]},
        "vars": {"type": "object", "additionalProperties": {"type": ["number", "string"]}},
        "parts": {"type": "object", "minProperties": 1, "maxProperties": 64,
                  "additionalProperties": NODE},
    },
}
