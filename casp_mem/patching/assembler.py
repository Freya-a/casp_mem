from casp_mem.segmentation.segmenter import validate

def assemble(text, spans, patches, locked):
    if not validate(text, spans):
        raise ValueError('invalid segmentation')
    ids = {s.id for s in spans}
    by_id = {}
    for p in patches:
        if p.span_id not in ids or p.span_id in locked or p.span_id in by_id:
            raise ValueError('patch overlaps a locked, unknown or duplicate span')
        by_id[p.span_id] = p
    parts, locations, pos = [], {}, 0
    for s in spans:
        original = text[s.start:s.end]
        piece = by_id[s.id].text if s.id in by_id else original
        if not isinstance(piece, str):
            raise ValueError('patch text must be a string')
        if s.id in by_id and piece and not piece[0].isspace():
            leading = original[:len(original) - len(original.lstrip())]
            if leading and (not parts or not parts[-1] or not parts[-1][-1].isspace()):
                piece = leading + piece
        locations[s.id] = (pos, pos + len(piece))
        parts.append(piece)
        pos += len(piece)
    return ''.join(parts), locations
