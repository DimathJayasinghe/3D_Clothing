import trimesh
import os
import uuid
import logging

logger = logging.getLogger(__name__)

def guess_measurements(image_path=None):
    """
    Mock AI estimation for measurements based on image.
    In a real app, this would call a Vision API (like OpenAI/Gemini).
    """
    # Just return some plausible defaults
    return {
        "height": 175.0,  # cm
        "weight": 70.0,   # kg
    }

def generate_avatar(height, weight, output_path):
    """
    Loads the base mannequin, scales it based on height/weight,
    and saves to output_path.
    """
    base_path = os.path.join(os.path.dirname(__file__), "static", "mannequin.glb")
    if not os.path.exists(base_path):
        raise FileNotFoundError("Base mannequin mesh not found!")
    return generate_avatar_from_mesh(base_path, height, weight, output_path)

def generate_avatar_from_mesh(input_path, height, weight, output_path):
    try:
        scene = trimesh.load(input_path, force="scene")
        
        # Base mannequin or standard human is approx 180cm tall and represents a 75kg person
        z_scale = height / 180.0
        target_vol_ratio = weight / 75.0
        xy_scale = (target_vol_ratio / z_scale) ** 0.5

        scale_matrix = trimesh.transformations.scale_matrix(1.0)
        scale_matrix[0, 0] = xy_scale
        scale_matrix[1, 1] = xy_scale
        scale_matrix[2, 2] = z_scale

        for node_name in scene.graph.nodes_geometry:
            scene.graph.update(node_name, matrix=scale_matrix)

        os.makedirs(os.path.dirname(output_path), exist_ok=True)
        scene.export(output_path)
        logger.info(f"Avatar generated: {output_path} (H:{height}, W:{weight})")
        return True
    except Exception as e:
        logger.error(f"Failed to generate avatar: {e}")
        raise e
