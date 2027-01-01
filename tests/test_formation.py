"""Exercise physical and operational invariants, including real cube interpolation."""
import unittest
from pathlib import Path
import numpy as np
from src.model import PRESETS, XYZ, LINEAR_INPUT, evaluate

try:
    import PyOpenColorIO as ocio
except ImportError:
    ocio = None

EXPORTS = Path(__file__).resolve().parents[1] / "exports"
Y = np.array([.2126, .7152, .0722])
PRIMARIES = np.vstack([np.eye(3), 1 - np.eye(3)])


class Formation(unittest.TestCase):
    def test_pivot_and_monotonicity(self):
        stops = .18 * np.exp2(np.linspace(-16, 16, 2049))
        for slope in PRESETS.values():
            rgb = evaluate(np.repeat(stops[:,None],3,axis=1), pf_slope=slope)
            self.assertTrue(np.all(np.diff(rgb,axis=0) >= 0))
            np.testing.assert_allclose(rgb[1024], .41, atol=1e-10)
            np.testing.assert_array_equal(rgb[:,0],rgb[:,2])
            rays = PRIMARIES[:,None,:]
            for basis, src in LINEAR_INPUT.items():
                for selected in {0,basis}:
                    signal = evaluate(rays*stops[None,:,None],src,selected,pf_slope=slope)
                    self.assertGreaterEqual(np.diff(signal**2.4 @ Y).min(), -1e-8)
                    haze = evaluate(rays*3 + stops[None,:,None],src,selected,pf_slope=slope)
                    self.assertGreaterEqual(np.diff(haze**2.4 @ Y).min(), -1e-8)
                    self.assertGreater(np.min(signal[:,-1,:]), .995)

    def test_direct_and_sensor(self):
        samples = np.vstack((PRIMARIES * 64, [.11,-.000002,.008], [-.3,.5,2]))
        for view in range(3):
            direct = evaluate(samples,pf_view=view)
            for basis,src in LINEAR_INPUT.items():
                # Same records must mean identical pixels on every direct path.
                np.testing.assert_array_equal(evaluate(samples,src,0,pf_view=view), direct)
                np.testing.assert_array_equal(evaluate(samples,src,basis,pf_view=view), direct)
                np.testing.assert_array_equal(evaluate(samples,0,basis,pf_view=view), direct)
        np.testing.assert_array_equal(evaluate(samples[6],pf_view=1),[0,1,0])

    def test_recoverable_camera_coordinates(self):
        # AWG4 red requires negative Rec.2020 green. Clipping it loses information.
        red = np.array([1.11946906,-.05848446,.00154745])
        np.testing.assert_array_equal(evaluate([1,0,0],4,4,pf_view=1), [0,1,0])
        np.testing.assert_array_equal(evaluate(red,1,3,pf_view=1), [0,0,0])
        expected = evaluate([4,0,0],4)
        np.testing.assert_allclose(evaluate(4*red,1,3),expected,atol=1e-7)
        self.assertGreater(abs(evaluate(np.maximum(0,4*red),1,3)-expected).max(), .14)

    def test_named_conversions(self):
        # Independent tabulated RGB-to-XYZ columns, rounded in the AWG3 spec.
        tables = {
            1: [[.4123908,.35758434,.18048079],[.21263901,.71516868,.07219232],[.01933082,.11919478,.95053215]],
            2: [[.638008,.214704,.097744],[.291954,.823841,-.115795],[.002798,-.067034,1.153294]],
            3: [[.70485832,.12976030,.11583731],[.25452418,.78147773,-.03600191],[0,0,1.08905775]],
            4: [[.63695805,.14461690,.16888098],[.26270021,.67799807,.05930172],[0,.02807269,1.06098506]],
        }
        rgb = np.random.default_rng(42).uniform(-.1,3,(2000,3))
        for src,mat in tables.items():
            np.testing.assert_allclose(XYZ[src],mat,rtol=0,atol=5.1e-7)
            for dst in tables:
                converted = rgb @ np.linalg.solve(tables[dst], mat).T
                np.testing.assert_allclose(evaluate(rgb,LINEAR_INPUT[src],dst),evaluate(converted),atol=3e-5)

    def test_log_cameras(self):
        # Encode relative scene exposures using the published ARRI formulae.
        rgb = np.random.default_rng(3).uniform(-.01,2,(4000,3))
        rgb[:4] = [[0]*3,[.18]*3,[.01059,.010591,.010592],[-.016,.002,.003]]
        log3 = np.where(rgb>.010591,.247190*np.log10(np.maximum(1e-8,5.555556*rgb+.052272))+.385537,
                        5.367655*rgb+.092809)
        a,b,c = (2**18-16)/117.45,928/1023,95/1023
        t = (2**(6-14*c/b)-64)/a
        slope = (14*np.log(2)*2**(6-14*c/b))/(a*b)
        rgb4 = rgb.copy()
        rgb4[-1] = [-.02, t, -.017]
        log4 = np.where(rgb4>=t,(np.log2(rgb4*a+64)-6)*b/14+c,(rgb4-t)/slope)
        for source,basis,encoded,linear in [(5,2,log3,rgb),(6,3,log4,rgb4)]:
            np.testing.assert_allclose(evaluate(encoded,source),evaluate(linear),atol=5e-6)
            np.testing.assert_array_equal(evaluate(encoded,source,basis),evaluate(encoded,source))
            np.testing.assert_allclose(evaluate(encoded,source,4),evaluate(linear,LINEAR_INPUT[basis],4),atol=1.5e-5)

    def test_red_emission_crossing_a_veil(self):
        # As the red light falls off and the neutral veil rises, the profile
        # should have one minimum. Extra extrema indicate a potential halo.
        t = np.linspace(0, 1, 1000)
        rgb = (.004 + 1.6*t**3)[:,None] + np.outer(80*np.exp(-18*t*t), [1,0,0])
        for camera,src in LINEAR_INPUT.items():
            for basis in {0,camera}:
                y = evaluate(rgb,src,basis)**2.4 @ Y
                self.assertGreater(y[0],.95)
                self.assertEqual(np.count_nonzero(np.diff(np.sign(np.diff(y)))),1)
                self.assertTrue(0 < np.argmin(y) < len(t)-1)

    def test_exposure_and_signs(self):
        rgb = np.random.default_rng(42).uniform(-1,4,(10000,3))
        np.testing.assert_allclose(evaluate(rgb, pf_ev=3), evaluate(rgb*8))
        for cross in (0,.14,.5):
            for flight in (-1,1):
                for ev in (-6,6):
                    for slope in (.7,1.5):
                        r = evaluate(rgb,pf_ev=ev,pf_bend=flight,pf_slope=slope,pf_cross=cross)
                        self.assertTrue(np.all(np.isfinite(r) & (r>=0) & (r<=1)))
        np.testing.assert_array_equal(evaluate([0,0,0]),np.zeros(3))
        np.testing.assert_array_equal(evaluate([96,0,0],pf_cross=0)[1:],[0,0])
        self.assertGreater(evaluate([96,0,0]).min(),.98)
        np.testing.assert_array_equal(evaluate([1,0,0],pf_view=2),[0,0,1])

    def test_lattice(self):
        for name, slope in PRESETS.items():
            path = EXPORTS / f"Pictureformer_01_LogC3_{name}.cube"
            table = np.loadtxt(path,skiprows=3)
            self.assertEqual(table.shape,(65**3,3))
            self.assertTrue(np.all((table>=0)&(table<=1)))
            ids = np.random.default_rng(23).integers(0,len(table),size=2000)
            triples = np.array(np.unravel_index(ids,(65,65,65)))[::-1].T/64
            np.testing.assert_allclose(table[ids],evaluate(triples,5,0,0,slope),atol=5.1e-8)


@unittest.skipUnless(ocio, "Use PyOpenColorIO 2.5 for independent comparisons")
class ColorIO(unittest.TestCase):
    def test_cube_interpolation(self):
        for name, slope in PRESETS.items():
            path = EXPORTS / f"Pictureformer_01_LogC3_{name}.cube"
            lut = ocio.FileTransform(src=str(path),interpolation=ocio.INTERP_TETRAHEDRAL)
            proc = ocio.Config.CreateRaw().getProcessor(lut).getDefaultCPUProcessor()
            samples = np.random.default_rng(42).uniform(0,1,(100000,3)).astype("f")
            expected = evaluate(samples,5,0,0,slope)
            proc.applyRGB(samples)
            err = abs(samples-expected)
            black = np.array([.092809357]*3,dtype="f")
            proc.applyRGB(black)
            print(f"{name}   p99 {np.quantile(err,.99):.6f}   max {err.max():.6f}   black {black.max():.6f}")
            self.assertLess(float(black.max()),.001)
            self.assertLess(np.quantile(err,.99),.001)
            self.assertLess(err.max(),.005)
