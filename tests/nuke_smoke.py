"""Run in a fresh licensed Nuke terminal process with -t --safe."""
from pathlib import Path
import tempfile
import nuke


def check_patches(group, source):
    group.setInput(0, source)
    for color, space, basis, view, expected in [
        ([.18,.18,.18], 0, 0, 0, [.41,.41,.41]),
        ([0,0,0], 0, 0, 0, [0,0,0]),
        ([.07,.2,1], 5, 0, 0, [.96053726,.97961574,.99885727]),
        ([.07,.2,1], 5, 2, 0, [.96053726,.97961574,.99885727]),
        ([1,0,0], 4, 4, 1, [0,1,0]),
        ([1,0,0], 4, 3, 1, [0,0,0]),
        ([1,0,0], 4, 3, 2, [0,0,1]),
        ([-.1,.18,2], 1, 3, 0, [.29454781,.60461488,.90561825]),
    ]:
        source["color"].setValue(color + [.5])
        group["pf_source"].setValue(space)
        group["pf_basis"].setValue(basis)
        group["pf_view"].setValue(view)
        actual = [group.sample(c, 8.5, 8.5) for c in ("red","green","blue","alpha")]
        assert all(abs(a-b)<.0001 for a,b in zip(actual,expected+[.5])), (color, actual)
        assert not group.error(), group.name()


if nuke.allNodes() or nuke.root().name() != "Root":
    raise RuntimeError("Run only in a fresh, empty Nuke terminal")
with tempfile.TemporaryDirectory() as folder:
    path = Path(__file__).resolve().parents[1] / "exports/Pictureformer_01.nk"
    src = nuke.nodes.Constant(name="TestPatch")
    src.setSelected(True)
    nuke.nodePaste(str(path))
    op = nuke.toNode("BDEPictureformer")
    check_patches(op, src)
    script = str(Path(folder)/"reopen.nk")
    nuke.scriptSaveAs(script)
    nuke.scriptClear()
    nuke.scriptOpen(script)
    saved = nuke.toNode("BDEPictureformer")
    assert saved.input(0).name() == "TestPatch"
    check_patches(saved, saved.input(0))
    print("Pictureformer native patch checks passed", nuke.NUKE_VERSION_STRING)
