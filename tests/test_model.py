from mfgr.model import BBox, Vec3


def test_bbox_size():
    b = BBox(min=Vec3(x=0, y=0, z=0), max=Vec3(x=10, y=20, z=5))
    assert b.size == (10, 20, 5)


def test_build123d_imports():
    from build123d import Box

    assert abs(Box(10, 20, 5).volume - 1000) < 1e-6
