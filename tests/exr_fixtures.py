"""Generate small local-file tests without distributing anyone's footage."""
import os
import sys
import numpy as np
import OpenEXR as exr


def rgb(values, shape=(19, 37), dtype='f'):
    return {c: np.full(shape, x, dtype=dtype) for c, x in zip('RGB', values)}


os.chdir(sys.argv[1])
signed = (-.125, .18, 8.)
header = {'chromaticities': (.64, .33, .30, .60, .15, .06, .3127, .3290),
          'compression': exr.PIZ_COMPRESSION}
channels = rgb(signed)
channels['B'][-1, -1] = .5
channels['A'] = np.zeros_like(channels['B'])
channels.update({'other.' + k: v for k, v in rgb((1, 2, 3), dtype='e').items()})
exr.File(header, channels).write('layer.exr')
tile = exr.TileDescription()
tile.xSize = tile.ySize = 16
exr.File({'tiles': tile, 'type': exr.tiledimage}, rgb((1., 2., 3.))).write('tile.exr')
window = (np.array([0, 0], dtype='i'), np.array([36, 18], dtype='i'))
exr.File([exr.Part({}, rgb(signed), 'one'),
          exr.Part({'displayWindow': window}, rgb((2, 3, 4), (22, 18)), 'two')]).write('multi.exr')
exr.File([exr.Part({'displayWindow': window}, rgb(signed, (1, 8193)), 'oversize'),
          exr.Part({'displayWindow': window}, rgb((.25, .5, 1)), 'proxy')]).write('mixed.exr')
exr.File({}, rgb((1, 2, np.nan))).write('nan.exr')
exr.File({}, rgb((1, 2, 3), (1, 8193))).write('large.exr')
exr.File({'compression': exr.DWAA_COMPRESSION}, rgb((1, 2, 3), (85, 93), 'e')).write('dwa.exr')
exr.File({}, {'Y': np.ones((3, 5), 'f')}).write('gray.exr')
if os.environ.get('WEBGPU_4K') == '1':
    exr.File({}, rgb(signed, (2161, 4097), 'e')).write('4k.exr')
