"""Estimate a sparse scene from selected original photographs, on CPU only.

The image list contains paths relative to --source. Keep different seasons and
unrelated places in separate selections. Panorama crops from a single capture
are not independent camera positions and must not be supplied as such.
Output is an unscaled reconstruction candidate, not a Gaussian or flight map.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sqlite3
from pathlib import Path

# The map-preparation task must not compete with the user's GPU workloads.
os.environ['CUDA_VISIBLE_DEVICES'] = ''

import pycolmap


def reconstruct(source, image_list, output, threads=4, max_image_size=3200):
    source, output = Path(source).resolve(), Path(output).resolve()
    names = list(dict.fromkeys(
        line.strip().replace('\\', '/')
        for line in Path(image_list).read_text(encoding='utf-8-sig').splitlines()
        if line.strip()
    ))
    inputs = []
    for name in names:
        path = (source / name).resolve()
        if not path.is_relative_to(source):
            raise ValueError(f'Image path escapes the source directory: {name}')
        inputs.append({'name': name, 'sha256': hashlib.sha256(path.read_bytes()).hexdigest()})

    output.mkdir(parents=True, exist_ok=True)
    selection_path = output / 'inputs.json'
    if selection_path.exists() and json.loads(selection_path.read_text(encoding='utf-8')) != inputs:
        raise ValueError('Existing reconstruction belongs to a different image selection')
    selection_path.write_text(json.dumps(inputs, indent=2, ensure_ascii=False), encoding='utf-8')
    database = output / 'features.db'
    sparse = output / 'sparse'
    sparse.mkdir(exist_ok=True)

    extraction = pycolmap.FeatureExtractionOptions()
    extraction.use_gpu = False
    extraction.num_threads = threads
    extraction.max_image_size = max_image_size
    matching = pycolmap.FeatureMatchingOptions()
    matching.use_gpu = False
    matching.num_threads = threads
    mapping = pycolmap.IncrementalPipelineOptions()
    mapping.num_threads = threads
    mapping.mapper.num_threads = threads
    mapping.ba_use_gpu = False
    mapping.random_seed = 0
    mapping.mapper.random_seed = 0
    mapping.max_runtime_seconds = 180
    # Three views can produce a small diagnostic component. This is not an
    # acceptance threshold; preserve COLMAP's geometric checks and label every
    # result as a candidate requiring coverage, scale and independent validation.
    mapping.min_model_size = 3

    pycolmap.extract_features(
        str(database), str(source), image_names=names,
        camera_mode=pycolmap.CameraMode.PER_IMAGE,
        extraction_options=extraction, device=pycolmap.Device.cpu,
    )
    pycolmap.match_exhaustive(str(database), matching_options=matching,
                             device=pycolmap.Device.cpu)
    models = pycolmap.incremental_mapping(str(database), str(source), str(sparse),
                                         options=mapping)
    components = []
    for index, model in models.items():
        folder = sparse / str(index)
        folder.mkdir(exist_ok=True)
        model.write(str(folder))
        components.append({
            'model': index,
            'registered_images': sorted(image.name for image in model.images.values()
                                        if image.has_pose),
            'points': model.num_points3D(),
            'mean_reprojection_error_pixels': model.compute_mean_reprojection_error(),
        })

    with sqlite3.connect(database) as db:
        image_names = dict(db.execute('SELECT image_id, name FROM images'))
        extracted = dict(db.execute(
            'SELECT images.name, keypoints.rows FROM images '
            'JOIN keypoints USING (image_id)'))
        missing_features = [name for name in names if not extracted.get(name)]
        pairs = []
        for pair_id, rows, config in db.execute(
                'SELECT pair_id, rows, config FROM two_view_geometries WHERE rows > 0'):
            a, b = pycolmap.pair_id_to_image_pair(pair_id)
            pairs.append({'images': [image_names[a], image_names[b]],
                          'inliers': rows, 'geometry_configuration': config})
    result = {
        # COLMAP can return a residual two-view model after discarding an
        # undersized reconstruction. Keep it as evidence, not a usable component.
        'status': 'sparse_candidate' if any(
            len(component['registered_images']) >= mapping.min_model_size
            for component in components
        ) else 'insufficient_geometry',
        'device': 'cpu', 'gpu_used': False, 'source': str(source),
        'input_images': len(inputs), 'pycolmap': pycolmap.__version__,
        'images_with_features': len(extracted),
        'images_without_features': missing_features,
        'feature_max_image_size': max_image_size,
        'original_images_modified': False,
        'geometrically_verified_pairs': sorted(pairs, key=lambda pair: -pair['inliers']),
        'components': components,
        'metric_scale': None, 'gaussian_trained': False, 'flight_qualified': False,
        'remaining': ['image coverage', 'independent pose validation', 'metric scale',
                      'source redistribution rights', 'Gaussian training',
                      'collision geometry', 'live camera integration'],
    }
    (output / 'reconstruction.json').write_text(
        json.dumps(result, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, required=True)
    parser.add_argument('--images-list', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--threads', type=int, default=4)
    parser.add_argument('--max-image-size', type=int, default=3200)
    args = parser.parse_args()
    result = reconstruct(args.source, args.images_list, args.output,
                         args.threads, args.max_image_size)
    print(json.dumps({key: result[key] for key in
                      ('status', 'input_images', 'images_with_features',
                       'images_without_features', 'components', 'gpu_used')},
                     ensure_ascii=False))


if __name__ == '__main__':
    main()
