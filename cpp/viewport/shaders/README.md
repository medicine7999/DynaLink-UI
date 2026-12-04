# Viewport shaders

`quad.vert` and `quad.frag` draw the LC image as a fullscreen triangle. CMake
embeds the prebuilt `.qsb` files. After editing a shader, regenerate them with
the `qsb` tool shipped in the PySide6 wheel:

```powershell
$qsb = ".venv\Lib\site-packages\PySide6\qsb.exe"
& $qsb --hlsl 50 -o cpp\viewport\shaders\quad.vert.qsb cpp\viewport\shaders\quad.vert
& $qsb --hlsl 50 -o cpp\viewport\shaders\quad.frag.qsb cpp\viewport\shaders\quad.frag
```
