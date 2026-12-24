"""Read JSON-RPC newline frames with a fixed memory ceiling."""
def frames(stream, limit=1_000_000):
    if limit<1:raise ValueError('Invalid limit')
    while True:
        line=stream.readline(limit+1)
        if not line:return
        if len(line)<=limit:
            yield line
            continue
        # Consume the remainder of this single oversize frame in bounded chunks.
        while line and not line.endswith(b'\n'):
            line=stream.readline(limit+1)
        yield None
