package pharmcare;

import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.OutputStream;
import java.io.RandomAccessFile;

/**
 * A file stream that really appends.
 *
 * CheerpJ opens {@code new FileOutputStream(file, true)} at the start of the
 * file instead of the end, so Beagle's second block of output overwrites the
 * header it wrote first. Seeking to the end by hand gives the right file.
 */
public final class AppendStream extends OutputStream {
    private final FileOutputStream fresh;
    private final RandomAccessFile end;

    public AppendStream(File file) throws IOException {
        this(file, false);
    }

    public AppendStream(File file, boolean append) throws IOException {
        fresh = append ? null : new FileOutputStream(file);
        end = append ? new RandomAccessFile(file, "rw") : null;
        if (append) {
            end.seek(end.length());
        }
    }

    @Override public void write(int b) throws IOException {
        if (append()) { end.write(b); } else { fresh.write(b); }
    }

    @Override public void write(byte[] b) throws IOException {
        write(b, 0, b.length);
    }

    @Override public void write(byte[] b, int from, int length) throws IOException {
        if (append()) { end.write(b, from, length); } else { fresh.write(b, from, length); }
    }

    @Override public void close() throws IOException {
        if (append()) { end.close(); } else { fresh.close(); }
    }

    private boolean append() {
        return end != null;
    }
}
