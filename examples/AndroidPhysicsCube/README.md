# Physics Cube

Open **AndroidPhysicsCube.nen** to see a cube with a dynamic rigid body fall to the floor. Tap the Android screen or left-click in Game View to reset the cube to a height of 3 and drop it again.

Choose **Build → Build Android Game APK** to export a debug APK for arm64-v8a and x86_64. The build uses Android SDK 35, NDK r27c and JDK 17. The APK is saved in the project's `dist/` folder.

## Run and edit the project

1. Add a node from the Node Library, or press **Tab** in the graph.
2. Select a node and press **F1** to see its inputs, outputs and usage examples.
3. Declare variables under **Scene > Scene Variables…**, then connect ports of the same type.
4. Press **F5** to play, **F6** to pause and **Shift+F5** to stop. Press **Ctrl+S** to save the project.

## Project documentation

Open **File > Project Markdown…** (**Ctrl+Shift+M**) to read, create or edit Markdown files. Choose **New .md**, enter `docs/notes.md` and press **Ctrl+S** in the Markdown window to save. The preview displays headings, lists, tables, code and images.

```markdown
![Example image](assets/example.png)
[Open the notes](docs/notes.md)
```

Paths are relative to the Markdown file. Save images in the project before linking to them. Include the Markdown files and their images when sharing the project. You can regenerate the cache and the contents of `generated/`, `build/` and `dist/`.
