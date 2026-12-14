package APP_PACKAGE;

import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.util.JsonReader;
import android.util.JsonToken;
import org.libsdl.app.SDLActivity;
import java.io.*;
import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.LinkOption;
import java.nio.file.attribute.BasicFileAttributes;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.zip.ZipEntry;
import java.util.zip.ZipInputStream;

public final class MainActivity extends SDLActivity {
    private File project;

    // Called by the native sprite loader on the asset-loading thread.
    // Read dimensions before allocating either bitmap or GPU upload storage.
    public static long webpDimensions(byte[] encoded) {
        BitmapFactory.Options options = new BitmapFactory.Options();
        options.inJustDecodeBounds = true;
        BitmapFactory.decodeByteArray(encoded, 0, encoded.length, options);
        if (!"image/webp".equals(options.outMimeType)) return 0;
        return ((long) options.outWidth << 32) | (options.outHeight & 0xffffffffL);
    }

    public static boolean decodeWebp(byte[] encoded, int width, int height, ByteBuffer rgba) {
        BitmapFactory.Options options = new BitmapFactory.Options();
        options.inScaled = false;
        options.inPremultiplied = false;
        options.inPreferredConfig = Bitmap.Config.ARGB_8888;
        Bitmap bitmap = BitmapFactory.decodeByteArray(encoded, 0, encoded.length, options);
        if (bitmap == null) return false;
        try {
            if (bitmap.getWidth() != width || bitmap.getHeight() != height ||
                bitmap.getConfig() != Bitmap.Config.ARGB_8888 || bitmap.getRowBytes() != width * 4 ||
                bitmap.getByteCount() != rgba.remaining()) return false;
            bitmap.copyPixelsToBuffer(rgba);
            return true;
        } finally {
            bitmap.recycle();
        }
    }

    private boolean matchesSize(File file, long size) {
        try {
            BasicFileAttributes info = Files.readAttributes(file.toPath(),
                    BasicFileAttributes.class, LinkOption.NOFOLLOW_LINKS);
            return info.isRegularFile() && info.size() == size;
        } catch (IOException unavailable) {
            return false;
        }
    }

    private boolean assetsReady(File directory) throws IOException {
        boolean hasIR = false;
        try (JsonReader reader = new JsonReader(new InputStreamReader(
                getAssets().open("asset-sizes.json"), StandardCharsets.UTF_8))) {
            reader.beginObject();
            while (reader.hasNext()) {
                String name = reader.nextName();
                if (!matchesSize(new File(directory, name), reader.nextLong())) return false;
                if (name.equals("game.ir.json")) hasIR = true;
            }
            reader.endObject();
            return hasIR && reader.peek() == JsonToken.END_DOCUMENT;
        } catch (IllegalStateException | NumberFormatException e) {
            throw new IOException("Invalid game asset index", e);
        }
    }

    private boolean reusable(ZipEntry entry, byte[] block, MessageDigest sha256) {
        byte[] extra = entry.getExtra();
        // Older exports and ZIP64 entries with additional metadata use normal extraction.
        if (extra == null || extra.length != 36 || extra[0] != 'N' || extra[1] != 'E'
                || extra[2] != 32 || extra[3] != 0) return false;
        File source = new File(project, entry.getName());
        if (!matchesSize(source, entry.getSize())) return false;
        try {
            if (!source.getCanonicalPath().startsWith(project.getCanonicalPath() + File.separator))
                return false;
            sha256.reset();
            try (FileInputStream old = new FileInputStream(source)) {
                for (int n; (n = old.read(block)) != -1;) sha256.update(block, 0, n);
            }
            return Arrays.equals(sha256.digest(), Arrays.copyOfRange(extra, 4, 36));
        } catch (IOException unavailable) {
            return false;
        }
    }

    private void extract(File stage, File journal) throws IOException {
        MessageDigest sha256;
        try {
            sha256 = MessageDigest.getInstance("SHA-256");
        } catch (NoSuchAlgorithmException e) {
            throw new IOException(e);
        }
        String base = stage.getCanonicalPath() + File.separator;
        byte[] block = new byte[65536];
        boolean updating = project.isDirectory();
        ArrayList<String> reuse = new ArrayList<>();
        try (ZipInputStream in = new ZipInputStream(new BufferedInputStream(getAssets().open("game.zip")))) {
            for (ZipEntry entry; (entry = in.getNextEntry()) != null;) {
                File file = new File(stage, entry.getName());
                if (!file.getCanonicalPath().startsWith(base)) throw new IOException("Invalid game asset path");
                if (entry.isDirectory()) continue;
                File parent = file.getParentFile();
                if (!parent.isDirectory() && !parent.mkdirs()) throw new IOException("Cannot create asset folder");
                if (file.exists()) throw new IOException("Duplicate game asset");
                if (updating && reusable(entry, block, sha256)) {
                    reuse.add(entry.getName());
                    continue;
                }
                try (FileOutputStream out = new FileOutputStream(file)) {
                    for (int n; (n = in.read(block)) != -1;) out.write(block, 0, n);
                    out.getFD().sync();
                }
            }
        }
        if (reuse.isEmpty()) return;
        // Android app storage can deny hard links. Persist the complete move list
        // before touching the active tree, so interrupted moves can be reversed.
        File temp = new File(getFilesDir(), "game-resource-moves.tmp");
        try (FileOutputStream stream = new FileOutputStream(temp);
             DataOutputStream out = new DataOutputStream(new BufferedOutputStream(stream))) {
            out.writeInt(reuse.size());
            for (String name : reuse) out.writeUTF(name);
            out.flush();
            stream.getFD().sync();
        }
        if (!temp.renameTo(journal)) throw new IOException("Cannot prepare resource moves");
        for (String name : reuse) {
            File target = new File(stage, name);
            if (target.exists()) throw new IOException("Duplicate game asset");
            File source = new File(project, name);
            if (!source.renameTo(target)) Files.copy(source.toPath(), target.toPath());
        }
    }

    private void recoverMoves(File stage, File journal) throws IOException {
        if (!journal.exists()) return;
        // Once the stage becomes the project, there is nothing left to undo.
        if (stage.isDirectory()) {
            String sourceRoot = stage.getCanonicalPath() + File.separator;
            String targetRoot = project.getCanonicalPath() + File.separator;
            try (DataInputStream in = new DataInputStream(new BufferedInputStream(new FileInputStream(journal)))) {
                int count = in.readInt();
                for (int i = 0; i < count; i++) {
                    String name = in.readUTF();
                    File source = new File(stage, name);
                    File target = new File(project, name);
                    if (!source.getCanonicalPath().startsWith(sourceRoot) ||
                            !target.getCanonicalPath().startsWith(targetRoot))
                        throw new IOException("Invalid resource move");
                    if (!target.exists() && !source.renameTo(target))
                        throw new IOException("Cannot restore game asset");
                }
            }
        }
        Files.delete(journal.toPath());
    }

    private void unpack() throws IOException {
        project = new File(getFilesDir(), "nodeengine-project");
        File stage = new File(getFilesDir(), "staged-game-resources");
        File retired = new File(getFilesDir(), "previous-game-resources");
        File journal = new File(getFilesDir(), "game-resource-moves");
        // Recover the last working tree if interrupted between the two activation renames.
        if (!project.exists() && retired.exists() && !retired.renameTo(project))
            throw new IOException("Cannot restore game resources");
        recoverMoves(stage, journal);
        String revision;
        try (BufferedReader r = new BufferedReader(new InputStreamReader(getAssets().open("revision.txt"), StandardCharsets.UTF_8))) {
            revision = r.readLine();
        }
        if (revision == null || !revision.matches("[a-f0-9]{64}")) throw new IOException("Invalid game revision");
        String marker = "." + revision;
        if (new File(project, marker).isFile() && assetsReady(project)) {
            if (stage.exists()) discard(stage);
            if (retired.exists()) discard(retired);
            return;
        }
        File ready = new File(stage, marker);
        if (!ready.isFile() || !assetsReady(stage)) {
            if (stage.exists()) discard(stage);
            if (!stage.mkdir()) throw new IOException("Cannot prepare game storage");
            try {
                extract(stage, journal);
                if (!assetsReady(stage)) throw new IOException("Incomplete game resources");
                if (!ready.createNewFile()) throw new IOException("Cannot mark game ready");
            } catch (IOException failure) {
                recoverMoves(stage, journal);
                discard(stage);
                throw failure;
            }
        }
        if (retired.exists()) discard(retired);
        if (project.exists() && !project.renameTo(retired)) {
            recoverMoves(stage, journal);
            throw new IOException("Cannot replace old game resources");
        }
        if (!stage.renameTo(project)) {
            if (retired.exists() && !retired.renameTo(project)) throw new IOException("Cannot restore game resources");
            recoverMoves(stage, journal);
            throw new IOException("Cannot activate game resources");
        }
        Files.deleteIfExists(journal.toPath());
        discard(retired);
    }
    private void discard(File file) {
        File[] children = Files.isSymbolicLink(file.toPath()) ? null : file.listFiles();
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
