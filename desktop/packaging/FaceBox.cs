// Local frame pipe. With no flags this is a passive Gray8 face detector.
// --video is requested only by Live mode when Qt cannot enumerate a camera.
using System;
using System.IO;
using System.Runtime.InteropServices.WindowsRuntime;
using System.Threading;
using System.Threading.Tasks;
using Windows.Graphics.Imaging;
using Windows.Media.Capture;
using Windows.Media.Capture.Frames;
using Windows.Media.FaceAnalysis;
using Windows.Media.MediaProperties;

class FaceBox {
    [MTAThread]
    static int Main(string[] args) {
        try {
            if (args.Length == 1 && args[0] == "--video")
                return Video().GetAwaiter().GetResult();
            if (!FaceDetector.IsSupported ||
                !FaceDetector.IsBitmapPixelFormatSupported(BitmapPixelFormat.Gray8)) return 2;
            var detector = FaceDetector.CreateAsync().AsTask().GetAwaiter().GetResult();
            var bytes = new byte[320 * 240];
            var input = Console.OpenStandardInput();
            Console.WriteLine("ready");
            while (true) {
                for (int offset = 0; offset < bytes.Length;) {
                    int n = input.Read(bytes, offset, bytes.Length - offset);
                    if (n == 0) return 0;
                    offset += n;
                }
                using (var bitmap = SoftwareBitmap.CreateCopyFromBuffer(
                        bytes.AsBuffer(), BitmapPixelFormat.Gray8, 320, 240)) {
                    var faces = detector.DetectFacesAsync(bitmap).AsTask().GetAwaiter().GetResult();
                    BitmapBounds box = new BitmapBounds();
                    foreach (var face in faces)
                        if (face.FaceBox.Width > box.Width) box = face.FaceBox;
                    Console.WriteLine("{0} {1} {2} {3}", box.X, box.Y, box.Width, box.Height);
                }
            }
        } catch (Exception ex) {
            Console.Error.WriteLine(ex.GetType().Name);
            return ex.HResult == unchecked((int)0x80070005) ? 5 : 3;
        }
    }

    // Windows' shared, video-only path. One requested frame at a time.
    static async Task<int> Video() {
        using (var capture = new MediaCapture()) {
            await capture.InitializeAsync(new MediaCaptureInitializationSettings {
                StreamingCaptureMode = StreamingCaptureMode.Video,
                SharingMode = MediaCaptureSharingMode.SharedReadOnly,
                MemoryPreference = MediaCaptureMemoryPreference.Cpu
            });
            MediaFrameSource src = null;
            foreach (var entry in capture.FrameSources) {
                if (entry.Value.Info.SourceKind != MediaFrameSourceKind.Color) continue;
                src = entry.Value;
                if (src.Info.MediaStreamType == MediaStreamType.VideoPreview) break;
            }
            if (src == null) return 4;
            var dim = src.CurrentFormat.VideoFormat;
            uint w = Math.Max(320u, (uint)Math.Round(240.0 * dim.Width / dim.Height));
            uint h = Math.Max(240u, (uint)Math.Round(320.0 * dim.Height / dim.Width));
            if (w*h > 1024*1024) return 4;
            var size = new BitmapSize {Width = w, Height = h};
            using (var wake = new AutoResetEvent(false))
            using (var reader = await capture.CreateFrameReaderAsync(src, MediaEncodingSubtypes.Bgra8, size)) {
                reader.FrameArrived += (s,e) => wake.Set();
                if (await reader.StartAsync() != MediaFrameReaderStartStatus.Success) return 4;
                var data = new byte[w*h*4];
                var output = Console.OpenStandardOutput();
                var input = Console.OpenStandardInput();
                Console.WriteLine("{0} {1}", w, h);
                while (input.ReadByte() >= 0) {
                    if (!wake.WaitOne(3000)) return 4;
                    using (var frame = reader.TryAcquireLatestFrame()) {
                        if (frame == null || frame.VideoMediaFrame == null) return 4;
                        using (var bitmap = frame.VideoMediaFrame.SoftwareBitmap) {
                            if (bitmap == null || bitmap.PixelWidth != w || bitmap.PixelHeight != h) return 4;
                            bitmap.CopyToBuffer(data.AsBuffer());
                            output.Write(data, 0, data.Length);
                            output.Flush();
                        }
                    }
                }
                await reader.StopAsync();
            }
        }
        return 0;
    }
}
