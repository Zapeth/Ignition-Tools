"""
This is a Blender plugin that adds an importer for Ignition track meshes.

Texture loading does not currently work (it kinda loads them, but doesn't apply them).

Patches welcome!
"""

#from os.path import splitext
import pathlib
import os
from itertools import chain
import bpy
from mathutils import Vector
import struct
from bpy_extras.io_utils import unpack_list
from bpy.props import (
    StringProperty,
)

from bpy_extras.io_utils import (
    ImportHelper,
    path_reference_mode,
)
from bpy_extras.image_utils import load_image
#from bpy_extras import node_shader_utils

# todo: extract/verify values from sys.col
sys_palette = []

bl_info = {
    "name": "Ignition Track Importer",
    "author": "Luke Benstead",
    "version": (1, 0, 20220430),
    "blender": (2, 73, 0),
    "location": "File > Import-Export",
    "description": "Import a track from the game Ignition",
    "warning": "",
    "wiki_url": "",
    "tracker_url": "",
    "category": "Import-Export"
}

def save_texture(tex, filename):
    """Save a Blender image as a PNG file and print the absolute path."""
    #save_dir = os.path.join(os.path.dirname(bpy.data.filepath), "Extracted_Textures")
    userdata = bpy.utils.resource_path('USER')
    save_dir = os.path.join(userdata, "Extracted_Textures")
    #print(f"Trying to save to: {save_dir}")
    print("Trying to save to: " + save_dir)

    os.makedirs(save_dir, exist_ok=True)  # Ensure directory exists
    save_path = os.path.join(save_dir, filename)  # Full save path

    tex.filepath_raw = save_path
    tex.file_format = 'PNG'
    tex.save_render(save_path)

    absolute_path = os.path.abspath(save_path)
    #print(f"Saved texture: {absolute_path}")
    print("Saved texture: " + absolute_path)

class ImportIgnitionTrack(bpy.types.Operator, ImportHelper):
    bl_idname = "import_scene.ignition_track"
    bl_label = 'Import Ignition Track'
    bl_options = {'PRESET'}
    filename_ext = ".MSH"
    filter_glob = StringProperty(
        default="*.MSH",
        options={'HIDDEN'}
    )
    path_mode = path_reference_mode
    check_extension = True

    def _read_palette(self, filename):
        #with open(filename, "rb") as f:
        with open(str(filename), "rb") as f:
            data = f.read()

        data = data[8:]  # Skip file-length, and unknown

        colours = []
        for i in range(256):
            buffer, data = data[:3], data[3:]
            colour = struct.unpack("<BBB", buffer)
            colours.append(
                (colour[0], colour[1], colour[2], 0 if i == 0 else 255)
            )

        return colours

    def create_error_material(self):
        mat = bpy.data.materials.new("ErrorMaterial")
        mat.use_nodes = True
        nodes = mat.node_tree.nodes
        links = mat.node_tree.links

        # Clear default nodes
        for node in nodes:
            nodes.remove(node)

        # Add emission shader
        emission = nodes.new(type='ShaderNodeEmission')
        emission.inputs['Color'].default_value = (1.0, 0.0, 1.0, 1.0)  # RGBA
        emission.inputs['Strength'].default_value = 10.0

        output = nodes.new(type='ShaderNodeOutputMaterial')

        # Link emission to output
        links.new(emission.outputs['Emission'], output.inputs['Surface'])

        return mat

    def _read_textures(self, filename, palette):
        #with open(filename, "rb") as f:
        with open(str(filename), "rb") as f:
            data = f.read()

        filestem = pathlib.PurePath(filename).stem

        textures = []
        tex_size = 256*256
        offset = 0

        #print(f"Texture file has room for {len(data)/tex_size} 256x256 textures.")
        print("Texture file has room for " + str(len(data)/tex_size) + " 256x256 textures.")

        while offset < len(data):
            chunk = data[offset:offset + tex_size]
            if len(chunk) < tex_size:
                chunk += bytes([0] * (tex_size - len(chunk)))   #pad the image
            texture = [palette[b] for b in chunk]
            textures.append(texture)
            offset += tex_size

        materials = []

        #add an error material
        materials.append(self.create_error_material())

        scale = 1.0 / 255.0
        #create materials from textures
        for i, texture in enumerate(textures):
            #tex = bpy.data.images.new(f"Texture_{filestem}_{i}", 256, 256, alpha=True)
            tex = bpy.data.images.new("Texture_" + filestem + "_{}".format(i), 256, 256, alpha=True)
            tex.pixels = list(chain(*[
                (r * scale, g * scale, b * scale, a * scale) for r,g,b,a in texture
            ]))

            #save_texture(tex, f"Texture_{filestem}_{i}.png")
            #save_texture(tex, "Texture_" + filestem + "_{}".format(i) + ".png")

            #mat = bpy.data.materials.new(f"Material_{filestem}_{i}")
            mat = bpy.data.materials.new("Material_ " + filestem + "_{}".format(i))
            mat.use_nodes = True

            ##print("materials:", list(mat.node_tree.nodes))
            bsdf = bsdf = mat.node_tree.nodes["Output"] #["Principled BSDF"]
            base_color_texture = mat.node_tree.nodes.new('ShaderNodeTexImage')
            base_color_texture.image = tex
            ##print("bsdf.inputs:", list(bsdf.inputs))
            ##print("bct.outputs:", list(base_color_texture.outputs))
            #link nodes
            #mat.node_tree.links.new(bsdf.inputs['Base Color'], base_color_texture.outputs['Color'])
            #mat.node_tree.links.new(bsdf.inputs['Alpha'],      base_color_texture.outputs['Alpha'])
            mat.node_tree.links.new(bsdf.inputs[0], base_color_texture.outputs[0])
            mat.node_tree.links.new(bsdf.inputs[1], base_color_texture.outputs[1])

            materials.append(mat)

        return materials

    def _read_mesh(self, filepath, mesh_count, places, materials = None):
        vertices = []
        faces = []
        uvs_per_face = []
        materials_per_face = []
        material_map = [] #maps the Ignition materialid/textureid to the mesh.material
        filestem = pathlib.PurePath(filepath).stem

        #with open(filepath, "rb") as f:
        with open(str(filepath), "rb") as f:
            data = f.read()

        msh = bpy.data.meshes.new(filestem + "_Mesh")
        obj = bpy.data.objects.new(filestem + "_Track", msh)

        #if there are materials, add them to the object. If condition for readability.
        if materials:
            #add all materials
            for mat in materials:
                #get index the next material that will be added (in other words, the amount of current materials)
                material_map.append(len(obj.data.materials))
                obj.data.materials.append(mat)

            #print(f"Added {len(material_map)} materials to material map. (Including error material)")
            print("Added " + str(len(material_map)) + " materials to material map. (Including error material)")

        #scale = 1.0 / 10.0
        #scale = 1.0
        scale = 1.0 / 100.0

        for j in range(mesh_count):
            buffer, data = data[:4], data[4:]
            vertex_count = struct.unpack("<i", buffer)[0]

            buffer, data = data[:4], data[4:]
            poly_count = struct.unpack("<i", buffer)[0]

            voffset = len(vertices)
            for i in range(vertex_count):
                buffer, data = data[:12], data[12:]  # 3 ints
                vertex = struct.unpack("<iii", buffer)

                x = vertex[0] + places[j][2]
                y = vertex[1] - places[j][3]
                z = vertex[2] + places[j][4]

                vertices.append((x * scale, -z * scale, -y * scale))

            for i in range(poly_count):
                buffer, data = data[:44], data[44:]
                poly = struct.unpack("<4i6I2H", buffer) # 1x unknown, 3x vertex index, 3x uv 16.16 fixed point, 2x unknown short
                uv_raw = poly[4:10]  # 3x (u, v) as 32 bit ints
                #face_uvs = [(uv_raw[i] / 65535.0, uv_raw[i + 1] / 65535.0) for i in range(0, 6, 2)]
                face_uvs = [(uv_raw[i] / 0xffff, uv_raw[i + 1] / 0xffff) for i in range(0, 6, 2)]
                faces.append((poly[1] + voffset, poly[2] + voffset, poly[3] + voffset))
                uvs_per_face.append(face_uvs)

                #materialid/textureid for this face
                materials_per_face.append(poly[11])

        msh.from_pydata(vertices, [], faces)
        msh.update(calc_edges=True)

        #uv_layer = msh.uv_layers.new(name="UVMap")
        msh.uv_textures.new(name="UVMap")
        #print("uv_layers.active:", msh.uv_layers.active)
        #print("uv_layers.active.data:", msh.uv_layers.active.data)
        uv_layer = msh.uv_layers.active.data

        for poly, uv_triplet, mat_id in zip(msh.polygons, uvs_per_face, materials_per_face):
            try:
                #set material index. +1 because the first material we added is our custom error material
                #if there are no materials, use the mat_id that is used in the *.msh file
                if materials:
                    poly.material_index = material_map[mat_id + 1]
                else:
                    poly.material_index = mat_id + 1
            except:
                poly.material_index = material_map[0] #error material
                #print(f"Invalid Material ({mat_id}). Applying error material.")
                print("Invalid Material " + mat_id + ". Applying error material.")

            for loop_index, uv in zip(poly.loop_indices, uv_triplet):
                #uv_layer.data[loop_index].uv = Vector(uv)
                uv_layer[loop_index].uv = Vector(uv)

        print("Read %d vertices from %d meshes\n" % (len(vertices), mesh_count))
        return obj

    def _read_places(self, filename):
        #with open(filename, "rb") as f:
        with open(str(filename), "rb") as f:
            data = f.read()

        buffer, data = data[:4], data[4:]
        mesh_count = struct.unpack("<i", buffer)[0]

        places = []
        for i in range(mesh_count):
            size = 8 + (3 * 4)
            buffer, data = data[:size], data[size:]
            place = struct.unpack("<iiiii", buffer)
            places.append(place)

        return mesh_count, places

    def execute(self, context):
        mesh_path = self.filepath
        #basepath = pathlib.PurePath(mesh_path).parent

        place_path  = pathlib.Path(mesh_path).with_suffix(".PLC")
        pal_path    = pathlib.Path(mesh_path).with_suffix(".COL")
        tex_path    = pathlib.Path(mesh_path).with_suffix(".TEX")

        print(place_path)
        print(pal_path)
        print(tex_path)

        #materials
        palette = []
        materials = None

        if pal_path.exists():
            palette = self._read_palette(pal_path)
        else:
            #print(f"Palette {pal_path} does not exist! Using SYS.COL")
            print("Palette " + pal_path + " does not exist! Using SYS.COL")
            palette = sys_palette

        materials = self._read_textures(tex_path, palette)

        #meshes
        mesh_count, places = self._read_places(place_path)
        obj = self._read_mesh(mesh_path, mesh_count, places, materials)

        #context.view_layer.active_layer_collection.collection.objects.link(obj)
        context.scene.objects.link(obj)
        context.scene.objects.active = obj
        obj.select = True

        return {'FINISHED'}


def menu_func_import_mesh(self, context):
    self.layout.operator(
        ImportIgnitionTrack.bl_idname, text="Ignition Track (.MSH)")


def make_annotations(cls):
    """Converts class fields to annotations if running with Blender 2.8"""
    if bpy.app.version < (2, 80):
        return cls
    bl_props = {k: v for k, v in cls.__dict__.items() if isinstance(v, tuple)}
    if bl_props:
        if '__annotations__' not in cls.__dict__:
            setattr(cls, '__annotations__', {})
        annotations = cls.__dict__['__annotations__']
        for k, v in bl_props.items():
            annotations[k] = v
            delattr(cls, k)
    return cls


def register():
    make_annotations(ImportIgnitionTrack)
    bpy.utils.register_class(ImportIgnitionTrack)
    #bpy.types.TOPBAR_MT_file_import.append(menu_func_import_mesh)
    bpy.types.INFO_MT_file_import.append(menu_func_import_mesh)


def unregister():
    bpy.utils.unregister_class(ImportIgnitionTrack)
    #bpy.types.TOPBAR_MT_file_import.remove(menu_func_import_mesh)
    bpy.types.INFO_MT_file_import.remove(menu_func_import_mesh)
