import sys, av

f = sys.argv[1]
with av.open(f) as i, av.open(sys.argv[2], 'w') as o:
    v = i.streams.video[0]
    a = list(i.streams.audio)
    dest = [o.add_stream_from_template(s) for s in a]
    # One keyframe per second keeps seeks in the generated short clip reproducible.
    s = o.add_stream(
        'libx265',
        rate=24,
        options={
            'preset': 'ultrafast',
            'x265-params': 'log-level=error:pools=1:frame-threads=1:keyint=24:scenecut=0:colorprim=bt2020:transfer=smpte2084:colormatrix=bt2020nc',
        },
    )
    s.width = v.width
    s.height = v.height
    s.pix_fmt = 'yuv420p10le'
    s.codec_context.color_primaries = 9
    s.codec_context.color_trc = 16
    s.codec_context.colorspace = 9
    for p in i.demux(v, *a):
        if p.stream.index == v.index:
            for fr in p.decode():
                fr = fr.reformat(format='yuv420p10le')
                fr.color_primaries = 9
                fr.color_trc = 16
                fr.colorspace = 9
                for pk in s.encode(fr):
                    o.mux(pk)
        elif p.dts is not None:
            p.stream = dest[[k.index for k in a].index(p.stream.index)]
            o.mux(p)
    for pk in s.encode():
        o.mux(pk)
with av.open(sys.argv[2]) as f:
    fr = next(f.decode(video=0))
    assert (fr.format.name, int(fr.color_trc), int(fr.color_primaries), int(fr.colorspace)) == ('yuv420p10le', 16, 9, 9)
    print('Verified synthetic 10-bit PQ/BT.2020 HEVC source')
