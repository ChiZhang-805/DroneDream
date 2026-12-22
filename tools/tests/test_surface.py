"""The learned surface is optional and cannot silently replace scene geometry."""

import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "maps"))
import neural

sys.path.pop(0)


class Subjects(unittest.TestCase):
    def test_curved_detail_does_not_replace_hybrids_or_explicit_changes(self):
        self.assertEqual(neural.profile("blue crystal seahorse"), "curl")
        self.assertEqual(neural.profile("copper gramophone"), "bell")
        self.assertEqual(neural.profile("amber mechanical dragonfly"), "wings")
        self.assertIsNone(neural.profile("a dragonfly with folded wings"))
        for text in ["seahorse-shaped ship", "a gramophone without a horn", "two seahorses",
                     "a silver dragon", "a village, gramophone"]:
            self.assertIsNone(neural.profile(text))

    def test_ambiguous_compounds_keep_the_noun_and_user_material(self):
        cases = [
            ("蓝色玻璃沙漏", "blue glass leak", "blue glass hourglass"),
            ("银色千纸鹤", "silver crane", "silver origami crane"),
            ("铜制留声机", "copper recorder", "copper gramophone"),
            ("绿松石色的鹦鹉螺", "green pine-stone Nautilus", "turquoise Nautilus"),
            ("蓝色水晶海马", "blue crystal seal", "blue crystal seahorse"),
            ("海豹", "seal", "seal"),
        ]
        for words, raw, expected in cases:
            self.assertEqual(neural.translate(words, lambda _, text=raw: text), expected)
        self.assertIn("copper gramophone", neural.prompts_for("copper gramophone", 2))
        self.assertEqual(neural.prompts_for("an unfamiliar bird", 2)[0], "an unfamiliar bird")

    def test_repeats_reuse_only_finished_shapes_with_the_same_prompt_and_seed(self):
        built = []

        def make(name, seed, check):
            built.append((name, seed))
            return b"mesh"

        generate = neural.remember(make, 8)
        for item in (("a", 1), ("a", 1), ("a", 2), ("b", 2), ("a", 1)):
            self.assertEqual(generate(*item, lambda: None), b"mesh")
        self.assertEqual(built, [("a", 1), ("a", 2), ("b", 2), ("a", 1)])

        def cancelled():
            raise InterruptedError

        with self.assertRaises(InterruptedError):
            generate("a", 1, cancelled)

    def test_preserves_colour_and_count_in_short_material_descriptions(self):
        def convert(_):
            return "Amber's mechanical dragonflies."

        self.assertEqual(neural.translate("琥珀机械蜻蜓", convert), "Amber mechanical dragonfly")
        self.assertIn("dragonflies", neural.translate("琥珀机械蜻蜓群", convert))

    def test_simple_windmill_keeps_blades_without_overriding_fantasy_designs(self):
        self.assertEqual(neural.tower_profile("Blue Windmill."), "mill")
        for words in ("a glass sculpture of a windmill", "a paper windmill", "floating windmill",
                      "windmill shaped like a dragon"):
            self.assertIsNone(neural.tower_profile(words))

    def test_variations_do_not_displace_a_chinese_subject(self):
        terms = {"一座青绿色石塔": "A turquoise stone tower."}
        self.assertEqual(
            neural.translate("一座青绿色石塔, flowing form with tapered ends", terms.__getitem__),
            "A turquoise stone tower, flowing form with tapered ends",
        )
        with self.assertRaisesRegex(ValueError, "translation"):
            neural.translate("一座青绿色石塔, flowing form with tapered ends", lambda _: "")


@unittest.skipUnless(all(importlib.util.find_spec(name) for name in
                        ("torch", "safetensors", "scipy")), "Needs the neural surface environment")
class Surface(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import torch

        sys.path.insert(0, str(Path(neural.__file__).parent))
        try:
            import surface
        finally:
            sys.path.pop(0)
        cls.surface = surface
        cls.torch = torch
        axis = torch.arange(-16, 17, dtype=torch.float32)
        x, y, z = torch.meshgrid(axis, axis, axis, indexing="ij")
        cls.loop = 2.5 - torch.hypot(torch.hypot(x, y) - 10, z)

    def test_swept_curves_have_closed_edges_and_finite_colours(self):
        torch = self.torch
        vertices = torch.tensor([[0., 0., 0.], [.5, .2, 1.], [-.4, .13, .6]])
        colours = torch.full_like(vertices, .6)
        for kind in ["curl", "bell", "wings"]:
            xyz, triangles, pigments = neural.sweep(torch, vertices, colours, kind, 8)
            self.assertTrue(torch.isfinite(xyz).all())
            self.assertTrue(torch.isfinite(pigments).all())
            self.assertEqual(pigments.shape, xyz.shape)
            self.assertLessEqual(len(xyz), 48000)
            self.assertAlmostEqual(float((xyz.amax(0)-xyz.amin(0)).max()), 1., places=5)
            edges = torch.stack([triangles, triangles.roll(-1, 1)], dim=2).reshape(-1, 2)
            _, counts = torch.unique(edges.sort(1).values, dim=0, return_counts=True)
            self.assertTrue((counts == 2).all())
            a, b, c = xyz[triangles].unbind(1)
            self.assertTrue((torch.linalg.cross(b-a, c-a).norm(dim=1)>1e-10).all())

    def test_rejects_separated_chunks_but_keeps_handles_and_intentional_groups(self):
        broken = self.torch.full_like(self.loop, -1.)
        broken[3:10, 4:14, 4:14] = 1
        broken[19:27, 4:14, 4:14] = 1
        with self.assertRaisesRegex(ValueError, "fragmented"):
            neural.refine(broken, whole=True)
        self.assertGreater((neural.refine(broken) > 0).sum().item(), 500)
        restored = neural.refine(self.loop, whole=True)
        self.assertTrue((restored[16, 16, :] < 0).all())

    def test_rejects_collapsed_or_corrupt_candidates(self):
        original = self.loop.clone()
        expected = neural.refine(original)
        for value in (float("nan"), -1., 1.):
            actual = neural.refine(original, denoise=lambda x, v=value: x.new_full(x.shape, v))
            self.assertTrue(actual.equal(expected))
        self.assertTrue(original.equal(self.loop))

    def test_calibration_preserves_a_thin_loop_and_closed_boundary(self):
        from safetensors.torch import save_file

        model = self.surface.network()
        with self.torch.no_grad():
            for param in model.parameters():
                param.zero_()
        with tempfile.TemporaryDirectory() as root:
            file = Path(root) / "filter.safetensors"
            save_file(model.state_dict(), file)
            apply = self.surface.load_filter(file, "cpu")
            raw = self.torch.tanh(self.loop * self.torch.linspace(.03, 2, 33))
            result = neural.refine(raw, denoise=apply)
            self.assertTrue((result > 0).equal(raw > 0))
            self.assertIsNone(apply(self.torch.zeros_like(raw)))

    def test_curved_training_resumes_and_keeps_thick_faces_and_openings(self):
        torch = self.torch
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.surface.train(root, 4, "cpu")
            base = root / "surface.safetensors"
            before = base.read_bytes()
            self.surface.train(root / "curves", 3, "cpu", adapt=base)
            self.surface.train(root / "curves", 4, "cpu", resume=True)
            self.assertEqual(before, base.read_bytes())
            apply = self.surface.load_filter(base, "cpu")
            self.assertTrue(hasattr(apply, "solid"))
            self.assertTrue((neural.refine(self.loop, denoise=apply)[16, 16, :] < 0).all())
        wall = torch.full((1, 1, 12, 12, 12), 3.)
        thin = self.surface.thin_weight(wall * .3)
        self.assertEqual(thin.min().item(), 1)
        self.assertEqual(self.surface.thin_weight(wall).max().item(), 0)

    def test_colour_only_recovers_a_single_unambiguous_hue_on_grey_material(self):
        torch = self.torch
        grey = torch.tensor([[.4, .4, .4], [.8, .0, .13]])
        red = neural.pigment(torch, grey, "a red beetle")
        self.assertGreater(red[0, 0], red[0, 2])
        torch.testing.assert_close(red[1], grey[1])
        for prompt in ("red and green beetle", "beetle without red spots", "beetle"):
            torch.testing.assert_close(neural.pigment(torch, grey, prompt), grey)

    def test_rejects_sealed_window_in_large_wall_on_each_axis(self):
        wall = self.torch.full((33,) * 3, -1.)
        wall[3:-3, 3:-3, 13:20] = 1
        open_wall = wall.clone()
        open_wall[14:19, 14:19, :] = -1
        for axis in range(3):
            original = open_wall.transpose(2, axis).numpy()
            self.assertTrue(neural.same_shape(original, original))
            self.assertFalse(neural.same_shape(original, wall.transpose(2, axis).numpy()))

    def test_resume_reproduces_steps_and_restores_inference_export(self):
        from safetensors.torch import load_file

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.surface.train(root, 4, "cpu")
            before = load_file(root / "surface.safetensors")
            (root / "surface.safetensors").unlink()
            self.surface.train(root, 4, "cpu", resume=True)
            self.torch.testing.assert_close(load_file(root / "surface.safetensors"), before)
            self.surface.train(root, 6, "cpu", resume=True)
            self.surface.train(root / "continuous", 6, "cpu")
            def state(folder):
                return self.torch.load(folder / "training.pt", weights_only=True)
            resumed, direct = state(root), state(root / "continuous")
            self.assertEqual(resumed["step"], 6)
            self.torch.testing.assert_close(resumed["model"], direct["model"])
            self.torch.testing.assert_close(resumed["optimizer"], direct["optimizer"])

    def test_overlapping_tiles_agree_after_removing_filter_margin(self):
        net = self.surface.network().eval()
        x, _ = self.surface.samples(78, "cpu", count=2)
        with self.torch.no_grad():
            left = self.surface.restore(net, x[..., :18])
            right = self.surface.restore(net, x[..., 6:])
        self.torch.testing.assert_close(left[..., 9:15], right[..., 3:9])

    def test_branch_and_sail_meshes_keep_paired_edges_and_finite_colours(self):
        torch = self.torch
        cloud = torch.nonzero(self.loop > 0).float()/18 - .9
        cloud[:, :2] *= .28
        cloud[:, 2] *= 5
        tint = torch.full_like(cloud, .19)
        for mesh in (neural.conifer(torch, cloud, tint, 405),
                     neural.architecture(torch, cloud, tint, "blue windmill", 405)):
            points, faces, colour = mesh
            self.assertLessEqual(len(points), 48000)
            self.assertTrue(torch.isfinite(points).all() and torch.isfinite(colour).all())
            edges = torch.cat([faces[:, [i, (i+1) % 3]] for i in range(3)])
            _, counts = edges.sort(dim=1).values.unique(dim=0, return_counts=True)
            self.assertTrue((counts == 2).all())
