"""
FastAPI application for the 3D Mesh POC.
Upload a shirt photo → Tripo3D generates mesh → optimize → store → render.
"""

import os
import uuid
import asyncio
import logging
from pathlib import Path
from contextlib import asynccontextmanager

from fastapi import FastAPI, UploadFile, File, Form, HTTPException, BackgroundTasks
from fastapi.staticfiles import StaticFiles
from fastapi.responses import HTMLResponse, FileResponse, JSONResponse
from dotenv import load_dotenv
import database
from database import init_db, create_model, update_model, get_model, get_all_models, delete_model
from tripo_client import TripoClient, TripoError
from mesh_optimizer import optimize_mesh

# Setup
load_dotenv()
logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger(__name__)

BASE_DIR = Path(__file__).parent
UPLOAD_DIR = BASE_DIR / "uploads"
MODELS_DIR = BASE_DIR / "static" / "models"
STATIC_DIR = BASE_DIR / "static"

# Ensure directories exist
UPLOAD_DIR.mkdir(exist_ok=True)
MODELS_DIR.mkdir(parents=True, exist_ok=True)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Initialize DB on startup."""
    await init_db()
    logger.info("Database initialized")
    yield

app = FastAPI(title="3D Mesh POC", lifespan=lifespan)

# Serve static files (models, frontend assets)
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/", response_class=HTMLResponse)
async def serve_frontend():
    """Serve the main HTML page."""
    index_path = STATIC_DIR / "index.html"
    if not index_path.exists():
        raise HTTPException(404, "Frontend not found")
    return FileResponse(str(index_path), media_type="text/html")


@app.post("/api/upload")
async def upload_and_generate(
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    name: str = Form("Shirt Model"),
):
    """
    Upload a shirt image and trigger the full pipeline:
    upload → Tripo3D → optimize → store → DB entry.
    Returns immediately with model_id; processing happens in background.
    """
    api_key = os.getenv("TRIPO3D_API_KEY")
    if not api_key or api_key == "your_api_key_here":
        raise HTTPException(400, "TRIPO3D_API_KEY not configured in .env file")

    # Validate file type
    if file.content_type not in ("image/jpeg", "image/png", "image/webp"):
        raise HTTPException(400, f"Unsupported image type: {file.content_type}. Use JPEG, PNG, or WebP.")

    # Save uploaded image
    file_id = str(uuid.uuid4())[:8]
    ext = file.filename.split(".")[-1] if "." in file.filename else "png"
    image_filename = f"{file_id}.{ext}"
    image_path = UPLOAD_DIR / image_filename

    content = await file.read()
    with open(image_path, "wb") as f:
        f.write(content)

    logger.info(f"Image saved: {image_path} ({len(content)/1024:.1f} KB)")

    # Create DB record in 'processing' status
    model_id = await create_model(
        name=name,
        original_image=f"/static/uploads/{image_filename}",
        status="processing",
    )

    # Run the pipeline in background
    background_tasks.add_task(_run_pipeline, model_id, str(image_path), api_key, file_id)

    return {"model_id": model_id, "status": "processing", "message": "Generation started. Poll /api/models/{id} for status."}


async def _run_pipeline(model_id: int, image_path: str, api_key: str, file_id: str):
    """Background task: Tripo3D generation → optimization → storage."""
    try:
        # Step 1: Generate with Tripo3D
        await update_model(model_id, status="generating")
        client = TripoClient(api_key)
        raw_path = str(MODELS_DIR / f"{file_id}_raw.glb")
        result = await client.generate_from_image(image_path, raw_path)

        await update_model(model_id, tripo_task_id=result["task_id"], status="optimizing")

        # Step 2: Optimize mesh
        optimized_path = str(MODELS_DIR / f"{file_id}.glb")
        opt_result = await asyncio.to_thread(
            optimize_mesh, raw_path, optimized_path, target_faces=20000, apply_draco=False
        )

        # Step 3: Update DB with final info
        relative_path = f"/static/models/{file_id}.glb"
        await update_model(
            model_id,
            filepath=relative_path,
            original_size_bytes=opt_result["original_size"],
            optimized_size_bytes=opt_result["optimized_size"],
            original_faces=opt_result["original_faces"],
            optimized_faces=opt_result["optimized_faces"],
            status="ready",
        )

        # Cleanup raw file
        if os.path.exists(raw_path):
            os.remove(raw_path)

        logger.info(f"Model {model_id} ready: {relative_path}")

    except TripoError as e:
        logger.error(f"Tripo3D error for model {model_id}: {e}")
        await update_model(model_id, status=f"error: {str(e)[:200]}")
    except Exception as e:
        logger.error(f"Pipeline error for model {model_id}: {e}", exc_info=True)
        await update_model(model_id, status=f"error: {str(e)[:200]}")


@app.get("/api/models")
async def list_models():
    """List all models."""
    models = await get_all_models()
    return {"models": models}


@app.get("/api/models/{model_id}")
async def get_model_by_id(model_id: int):
    """Get a single model by ID."""
    model = await get_model(model_id)
    if not model:
        raise HTTPException(404, "Model not found")
    return model


@app.get("/api/avatars")
async def get_avatars():
    """Get all avatars."""
    avatars = await database.get_all_avatars()
    return {"avatars": avatars}


@app.get("/api/tryons")
async def get_tryons():
    """Get all VTO combinations."""
    tryons = await database.get_all_tryons()
    return {"tryons": tryons}


from avatar_generator import generate_avatar, guess_measurements
import subprocess

@app.post("/api/avatar")
async def create_avatar_endpoint(
    background_tasks: BackgroundTasks,
    height: float = Form(None),
    weight: float = Form(None),
    image: UploadFile = File(None)
):
    """Generate a custom avatar based on measurements (or guess from image)."""
    if not height or not weight:
        guesses = guess_measurements()
        height = height or guesses["height"]
        weight = weight or guesses["weight"]
    
    api_key = os.getenv("TRIPO3D_API_KEY")
    avatar_id = str(uuid.uuid4())[:8]
    
    if image and image.size > 0:
        # Save image
        ext = image.filename.split(".")[-1] if "." in image.filename else "png"
        image_filename = f"avatar_{avatar_id}.{ext}"
        image_path = UPLOAD_DIR / image_filename
        content = await image.read()
        with open(image_path, "wb") as f:
            f.write(content)
            
        db_id = await database.create_avatar(
            name=f"Realistic Avatar (H:{height}cm)",
            filepath="",
            height=height,
            weight=weight,
            original_image=f"/static/uploads/{image_filename}"
        )
        
        # update status to processing
        await database.update_avatar(db_id, status='processing')
        
        background_tasks.add_task(_run_avatar_pipeline, db_id, str(image_path), api_key, avatar_id, height, weight)
        return {"id": db_id, "status": "processing", "height": height, "weight": weight}
    else:
        # Procedural mannequin fallback
        output_path = STATIC_DIR / "models" / f"avatar_{avatar_id}.glb"
        generate_avatar(height, weight, str(output_path))
        
        db_id = await database.create_avatar(
            name=f"Mannequin (H:{height}cm)",
            filepath=f"/static/models/avatar_{avatar_id}.glb",
            height=height,
            weight=weight
        )
        return {"id": db_id, "status": "ready", "filepath": f"/static/models/avatar_{avatar_id}.glb", "height": height, "weight": weight}


async def _run_avatar_pipeline(avatar_id: int, image_path: str, api_key: str, file_id: str, height: float, weight: float):
    client = TripoClient(api_key=api_key)
    raw_glb_path = STATIC_DIR / "models" / f"{file_id}_raw.glb"
    final_glb_path = STATIC_DIR / "models" / f"avatar_{file_id}.glb"
    
    try:
        # 1. Upload & Generate with Tripo
        image_token = await client.upload_image(image_path)
        await database.update_avatar(avatar_id, status='generating')
        
        # We prompt Tripo for a full body human standing straight.
        task_id = await client.create_task(
            image_token,
            model_version="v2.0-20240919",
            # Add a prompt to encourage standing realistic human
            prompt="A realistic 3D model of a human standing straight, arms slightly down, full body."
        )
        await database.update_avatar(avatar_id, status='generating')
        
        task_data = await client.poll_task(task_id)
        await client.download_model(task_data, str(raw_glb_path))
        
        await database.update_avatar(avatar_id, status='optimizing')
        
        # 2. Scale the generated human!
        from avatar_generator import generate_avatar_from_mesh
        scaled_glb_path = STATIC_DIR / "models" / f"scaled_{file_id}.glb"
        generate_avatar_from_mesh(str(raw_glb_path), height, weight, str(scaled_glb_path))
        
        # 3. Optimize the avatar to remove internal fillings and reduce file size
        from mesh_optimizer import optimize_mesh
        optimize_mesh(str(scaled_glb_path), str(final_glb_path), target_faces=30000)
        
        # Clean up intermediate files
        if os.path.exists(scaled_glb_path):
            os.remove(scaled_glb_path)
        
        # 4. Complete
        await database.update_avatar(avatar_id, status='ready', filepath=f"/static/models/avatar_{file_id}.glb")
        logger.info(f"Avatar pipeline completed: {final_glb_path}")
        
    except Exception as e:
        logger.error(f"Avatar Pipeline error for {avatar_id}: {e}")
        await database.update_avatar(avatar_id, status=f"error: {str(e)}")


@app.post("/api/tryon")
async def create_tryon_endpoint(
    avatar_id: int = Form(...),
    model_id: int = Form(...)
):
    """Merge a 3D shirt onto a 3D avatar."""
    avatar = await database.get_avatar(avatar_id)
    model = await database.get_model(model_id)
    
    if not avatar or not model:
        raise HTTPException(404, "Avatar or Model not found")
        
    avatar_path = "." + avatar["filepath"]
    shirt_path = "." + model["filepath"]
    
    tryon_uid = str(uuid.uuid4())[:8]
    output_path = STATIC_DIR / "models" / f"tryon_{tryon_uid}.glb"
    
    # Calculate scale/offset
    zScale = avatar["height"] / 180.0
    xyScale = ((avatar["weight"] / 75.0) / zScale) ** 0.5
    # Move the shirt up to the torso height
    zOffset = 1.0 * zScale
    
    try:
        subprocess.run([
            "node", "vto_merge.js", 
            str(avatar_path), str(shirt_path), str(output_path),
            str(xyScale), str(zScale), str(zOffset)
        ], check=True, capture_output=True, text=True)
    except subprocess.CalledProcessError as e:
        logger.error(f"VTO Merge failed: {e.stderr}")
        raise HTTPException(500, f"VTO Merge failed: {e.stderr}")
    
    db_id = await database.create_tryon(avatar_id, model_id, f"/static/models/tryon_{tryon_uid}.glb")
    return {"id": db_id, "filepath": f"/static/models/tryon_{tryon_uid}.glb"}


@app.delete("/api/models/{model_id}")
async def delete_model_by_id(model_id: int):
    """Delete a model and its files."""
    model = await get_model(model_id)
    if not model:
        raise HTTPException(404, "Model not found")

    # Delete the GLB file
    if model.get("filepath"):
        file_path = str(BASE_DIR) + model["filepath"]
        if os.path.exists(file_path):
            os.remove(file_path)

    # Delete DB record
    await delete_model(model_id)
    return {"message": "Model deleted"}


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)
