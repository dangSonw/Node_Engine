package APP_PACKAGE;

import org.libsdl.app.SDLActivity;
import org.json.JSONException;
import org.json.JSONObject;
import java.io.*;
import java.nio.charset.StandardCharsets;
import java.util.Iterator;
import java.util.zip.ZipEntry;
import java.util.zip.ZipInputStream;

public final class MainActivity extends SDLActivity {
    private File project;

    private JSONObject assetSizes() throws IOException {
        try (BufferedReader reader = new BufferedReader(new InputStreamReader(
                getAssets().open("asset-sizes.json"), StandardCharsets.UTF_8))) {
            StringBuilder json = new StringBuilder();
            for (String line; (line = reader.readLine()) != null;) json.append(line);
            return new JSONObject(json.toString());
        } catch (JSONException e) {
            throw new IOException("Invalid game asset index", e);
        }
    }

    private boolean assetsReady(File directory, JSONObject sizes) {
        for (Iterator<String> names = sizes.keys(); names.hasNext();) {
            String name = names.next();
            File file = new File(directory, name);
            if (!file.isFile() || file.length() != sizes.optLong(name, -1)) return false;
        }
        return sizes.has("game.ir.json");
    }

    private void unpack() throws IOException {
        project = new File(getFilesDir(), "nodeengine-project");
        String revision;
        try (BufferedReader r = new BufferedReader(new InputStreamReader(getAssets().open("revision.txt"), StandardCharsets.UTF_8))) {
            revision = r.readLine();
        }
        if (revision == null || !revision.matches("[a-f0-9]{64}")) throw new IOException("Invalid game revision");
        File ready = new File(project, "." + revision);
        JSONObject sizes = assetSizes();
        File retired = new File(getFilesDir(), "previous-game-resources");
        if (ready.isFile() && assetsReady(project, sizes)) {
            if (retired.exists()) discard(retired);
            return;
        }
        File stage = new File(getFilesDir(), "staged-game-resources");
        if (stage.exists()) discard(stage);
        if (!stage.mkdir()) throw new IOException("Cannot prepare game storage");
        String base = stage.getCanonicalPath() + File.separator;
        byte[] block = new byte[65536];
        try (ZipInputStream in = new ZipInputStream(getAssets().open("game.zip"))) {
            for (ZipEntry entry; (entry = in.getNextEntry()) != null;) {
                File file = new File(stage, entry.getName());
                if (!file.getCanonicalPath().startsWith(base)) throw new IOException("Invalid game asset path");
                if (entry.isDirectory()) continue;
                File parent = file.getParentFile();
                if (!parent.isDirectory() && !parent.mkdirs()) throw new IOException("Cannot create asset folder");
                try (FileOutputStream out = new FileOutputStream(file)) {
                    for (int n; (n = in.read(block)) != -1;) out.write(block, 0, n);
                    out.getFD().sync();
                }
            }
        }
        if (!assetsReady(stage, sizes)) throw new IOException("Incomplete game resources");
        if (!new File(stage, "."+revision).createNewFile())
            throw new IOException("Cannot mark game ready");
        if (retired.exists()) discard(retired);
        if (project.exists() && !project.renameTo(retired)) throw new IOException("Cannot replace old game resources");
        if (!stage.renameTo(project)) {
            retired.renameTo(project);
            throw new IOException("Cannot activate game resources");
        }
        discard(retired);
    }
    private void discard(File file) {
        File[] children = file.listFiles();
        if (children != null) for (File child : children) discard(child);
        file.delete();
    }
    @Override public void loadLibraries() {
        try {
            unpack();
        } catch (IOException error) {
            throw new IllegalStateException("Cannot prepare game resources: " + error.getMessage(), error);
        }
        super.loadLibraries();
    }
    @Override protected String[] getLibraries() { return new String[]{"SDL3","SDL3_image","SDL3_mixer","node_android_game"}; }
    @Override protected String[] getArguments() {
        String root = project.getPath();
        java.util.ArrayList<String> args = new java.util.ArrayList<>(java.util.Arrays.asList(
            "--ir", new File(project,"game.ir.json").getPath(), "--project-root",root,
            "--save-root", new File(getFilesDir(),"saves").getPath()));
        int frames = getIntent().getIntExtra("node_engine_test_frames",0);
        if (frames > 0 && frames <= 3600) {
            args.add("--frames"); args.add(Integer.toString(frames));
            args.add("--output"); args.add(new File(getFilesDir(),"test-state.json").getPath());
            args.add("--capture"); args.add(new File(getFilesDir(),"test-frame.bmp").getPath());
        }
        return args.toArray(new String[0]);
    }
}
