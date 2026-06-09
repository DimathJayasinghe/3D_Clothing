import { Document, NodeIO } from '@gltf-transform/core';
import { mergeDocuments } from '@gltf-transform/functions';
import fs from 'fs';

async function mergeVTO() {
    const args = process.argv.slice(2);
    if (args.length < 6) {
        console.error("Usage: node vto_merge.js <avatar.glb> <shirt.glb> <out.glb> <xyScale> <zScale> <zOffset>");
        process.exit(1);
    }

    const avatarPath = args[0];
    const shirtPath = args[1];
    const outPath = args[2];
    const xyScale = parseFloat(args[3]);
    const zScale = parseFloat(args[4]);
    const zOffset = parseFloat(args[5]);

    const io = new NodeIO();

    try {
        const avatarDoc = await io.read(avatarPath);
        const shirtDoc = await io.read(shirtPath);

        // Scale and translate the shirt's root nodes
        const shirtRoot = shirtDoc.getRoot();
        const nodes = shirtRoot.listNodes();
        
        for (const node of nodes) {
            // Only apply to top-level nodes of the scene
            const scale = node.getScale();
            node.setScale([scale[0] * xyScale, scale[1] * xyScale, scale[2] * zScale]);
            
            const trans = node.getTranslation();
            node.setTranslation([trans[0], trans[1], trans[2] + zOffset]);
        }

        // Merge shirt into avatar doc
        await mergeDocuments(avatarDoc, shirtDoc);

        // After merging, the shirt nodes might be in a separate scene.
        // We need to move all top-level nodes into the avatar's default scene.
        const root = avatarDoc.getRoot();
        const scenes = root.listScenes();
        if (scenes.length > 1) {
            const mainScene = scenes[0];
            for (let i = 1; i < scenes.length; i++) {
                const extraScene = scenes[i];
                for (const child of extraScene.listChildren()) {
                    mainScene.addChild(child);
                }
                extraScene.dispose(); // Remove the extra scene
            }
        }

        // Consolidate buffers to a single buffer for GLB format
        const buffer = root.listBuffers()[0] || root.addBuffer();
        for (const accessor of root.listAccessors()) {
            accessor.setBuffer(buffer);
        }
        for (const buf of root.listBuffers()) {
            if (buf !== buffer) buf.dispose();
        }

        await io.write(outPath, avatarDoc);
        console.log(`Successfully merged VTO: ${outPath}`);
    } catch (e) {
        console.error("VTO Merge Error:", e);
        process.exit(1);
    }
}

mergeVTO();
