import trimesh
import numpy as np

def create_capsule(height, radius, color):
    # A simple cylinder with spheres on ends
    cylinder = trimesh.creation.cylinder(radius, height)
    sphere1 = trimesh.creation.icosphere(radius=radius)
    sphere1.apply_translation([0, 0, height/2])
    sphere2 = trimesh.creation.icosphere(radius=radius)
    sphere2.apply_translation([0, 0, -height/2])
    mesh = trimesh.util.concatenate([cylinder, sphere1, sphere2])
    mesh.visual.vertex_colors = color
    return mesh

# Dimensions for a 175cm standard human (approximate)
# Colors: neutral gray/skin tone
color = [200, 180, 160, 255]

# Torso (centered around origin initially, later moved up)
torso = create_capsule(height=0.5, radius=0.15, color=color)
torso.apply_translation([0, 0, 1.0])

# Head
head = trimesh.creation.icosphere(radius=0.12)
head.visual.vertex_colors = color
head.apply_translation([0, 0, 1.5])

# Arms
arm_l = create_capsule(height=0.6, radius=0.06, color=color)
arm_l.apply_translation([0.25, 0, 0.9])
arm_r = create_capsule(height=0.6, radius=0.06, color=color)
arm_r.apply_translation([-0.25, 0, 0.9])

# Legs
leg_l = create_capsule(height=0.8, radius=0.08, color=color)
leg_l.apply_translation([0.1, 0, 0.4])
leg_r = create_capsule(height=0.8, radius=0.08, color=color)
leg_r.apply_translation([-0.1, 0, 0.4])

scene = trimesh.Scene([torso, head, arm_l, arm_r, leg_l, leg_r])
scene.export("static/mannequin.glb")
print("Mannequin created.")
