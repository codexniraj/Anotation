param(
    [string]$InputMp4 = "c:\Users\Admin\OneDrive - Digineous Technologies Private Limited\Desktop\niraj\DinexMonitor-recovered\Dinex POC 2 photo and Video\raw_2026-12-08_15-00-00.mp4",
    [string]$OutputMp4 = "D:\DINEX_POC\09_results_reports\dinex_poc2_5min_demo_1500_1505.mp4",
    [string]$RoiJson = "D:\DINEX_POC\03_roi_config\stations_roi.json",
    [int]$MaxSeconds = 300,
    [int]$TargetFps = 5,
    [string]$DebugDir = ""
)

$ErrorActionPreference = "Stop"
$outDir = Split-Path -Parent $OutputMp4
if (-not (Test-Path $outDir)) { New-Item -ItemType Directory -Path $outDir -Force | Out-Null }
if ($DebugDir -and -not (Test-Path $DebugDir)) { New-Item -ItemType Directory -Path $DebugDir -Force | Out-Null }

# Build lightweight JSON config bundle for C# (avoid JavaScriptSerializer quirks cleanly)
$roi = Get-Content $RoiJson -Raw | ConvertFrom-Json
$w = 1280; $h = 720

# Keyframe boxes from verified D:\DINEX_POC\07_bbox_dataset\station_1\metadata + verified 150000/150225 crops
# Crop offset on station_1: x0=688, y0=410
$keyframes = @(
    @{ startSec = 0.0; endSec = 8.0; label = "15:00:00"; boxes = @(
        @{ cls="part";    x1=688+122; y1=410+32;  x2=688+258; y2=410+155; trust=1.00 },
        @{ cls="h1";      x1=688+122; y1=410+85;  x2=688+224; y2=410+199; trust=1.00 },
        @{ cls="h2";      x1=688+226; y1=410+100; x2=688+290; y2=410+199; trust=1.00 },
        @{ cls="hammer";  x1=688+268; y1=410+150; x2=688+322; y2=410+170; trust=0.90 }
    )},
    @{ startSec = 26.0; endSec = 36.0; label = "15:00:30"; boxes = @(
        @{ cls="part";    x1=688+122; y1=410+32;  x2=688+258; y2=410+162; trust=1.00 },
        @{ cls="h1";      x1=688+45;  y1=410+84;  x2=688+94;  y2=410+199; trust=1.00 },
        @{ cls="h2";      x1=688+164; y1=410+92;  x2=688+267; y2=410+199; trust=1.00 },
        @{ cls="hammer";  x1=688+266; y1=410+152; x2=688+320; y2=410+170; trust=1.00 }
    )},
    @{ startSec = 86.0; endSec = 96.0; label = "15:01:30"; boxes = @(
        @{ cls="part";    x1=688+122; y1=410+32;  x2=688+254; y2=410+150; trust=0.90 },
        @{ cls="h1";      x1=688+92;  y1=410+83;  x2=688+192; y2=410+199; trust=1.00 },
        @{ cls="h2";      x1=688+212; y1=410+44;  x2=688+312; y2=410+199; trust=1.00 }
    )},
    @{ startSec = 141.0; endSec = 151.0; label = "15:02:25"; boxes = @(
        @{ cls="part";    x1=688+122; y1=410+32;  x2=688+258; y2=410+155; trust=0.85 },
        @{ cls="h1";      x1=688+65;  y1=410+58;  x2=688+162; y2=410+199; trust=1.00 },
        @{ cls="h2";      x1=688+175; y1=410+148; x2=688+240; y2=410+199; trust=0.85 },
        @{ cls="welding"; x1=688+100; y1=410+35;  x2=688+215; y2=410+130; trust=0.95 },
        @{ cls="hammer";  x1=688+272; y1=410+148; x2=688+324; y2=410+170; trust=0.90 }
    )},
    @{ startSec = 176.0; endSec = 186.0; label = "15:03:00"; boxes = @(
        @{ cls="part";    x1=688+122; y1=410+32;  x2=688+254; y2=410+155; trust=1.00 },
        @{ cls="h1";      x1=688+66;  y1=410+48;  x2=688+160; y2=410+199; trust=1.00 },
        @{ cls="h2";      x1=688+208; y1=410+68;  x2=688+298; y2=410+199; trust=1.00 },
        @{ cls="welding"; x1=688+248; y1=410+68;  x2=688+289; y2=410+120; trust=0.85 }
    )},
    @{ startSec = 236.0; endSec = 246.0; label = "15:04:00"; boxes = @(
        @{ cls="part";    x1=688+122; y1=410+32;  x2=688+255; y2=410+160; trust=1.00 },
        @{ cls="h1";      x1=688+16;  y1=410+50;  x2=688+118; y2=410+199; trust=1.00 },
        @{ cls="h2";      x1=688+97;  y1=410+0;   x2=688+190; y2=410+46;  trust=0.70 },
        @{ cls="welding"; x1=688+18;  y1=410+58;  x2=688+72;  y2=410+112; trust=0.90 },
        @{ cls="hammer";  x1=688+250; y1=410+148; x2=688+304; y2=410+174; trust=1.00 }
    )}
)

$cs = @"
using System;
using System.IO;
using System.Collections.Generic;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Drawing.Imaging;
using System.Runtime.InteropServices;

public class StationDef {
    public string Id;
    public string ShortTag;
    public Point[] PartPoly;
    public Point[] ActPoly; // optional
    public Point BadgePos;
    public List<int> SampleIndices = new List<int>();
    public double SmoothMotion = 0.0;
    public double ActiveStreakSec = 0.0;
    public double IdleSec = 0.0;
    public double TotalWorkSec = 0.0;
    public double TotalIdleSec = 0.0;
    public bool ArcActive = false;
    public Rectangle MotionBlob = Rectangle.Empty;
}

public class BBoxDef {
    public string Cls;
    public int X1, Y1, X2, Y2;
    public double Trust;
}

public class KeyframeDef {
    public double StartSec, EndSec;
    public string Label;
    public List<BBoxDef> Boxes = new List<BBoxDef>();
}

public class Dinex5MinDemoRenderer {
    [DllImport("mfplat.dll", ExactSpelling=true)] static extern int MFStartup(int version, int dwFlags);
    [DllImport("mfplat.dll", ExactSpelling=true)] static extern int MFShutdown();
    [DllImport("mfplat.dll", ExactSpelling=true)] static extern int MFCreateMediaType(out IMFMediaType ppMFType);
    [DllImport("mfplat.dll", ExactSpelling=true)] static extern int MFCreateAttributes(out IMFAttributes ppMFAttributes, uint cInitialSize);
    [DllImport("mfplat.dll", ExactSpelling=true)] static extern int MFCreateMemoryBuffer(int cbMaxLength, out IMFMediaBuffer ppBuffer);
    [DllImport("mfplat.dll", ExactSpelling=true)] static extern int MFCreateSample(out IMFSample ppIMFSample);
    [DllImport("mfreadwrite.dll", ExactSpelling=true, CharSet=CharSet.Unicode)]
    static extern int MFCreateSinkWriterFromURL(string pwszOutputURL, IntPtr pByteStream, IMFAttributes pAttributes, out IMFSinkWriter ppSinkWriter);
    [DllImport("mfreadwrite.dll", ExactSpelling=true, CharSet=CharSet.Unicode)]
    static extern int MFCreateSourceReaderFromURL(string pwszURL, IMFAttributes pAttributes, out IMFSourceReader ppSourceReader);

    [ComImport, InterfaceType(ComInterfaceType.InterfaceIsIUnknown), Guid("2cd2d921-c447-44a7-a13c-4adabfc247e3")]
    public interface IMFAttributes {
        int GetItem(ref Guid guidKey, IntPtr pValue); int GetItemType(ref Guid guidKey, out int pType);
        int CompareItem(ref Guid guidKey, IntPtr Value, out bool pbResult); int Compare(IMFAttributes pTheirs, int MatchType, out bool pbResult);
        int GetUINT32(ref Guid guidKey, out uint punValue); int GetUINT64(ref Guid guidKey, out ulong punValue);
        int GetDouble(ref Guid guidKey, out double pfValue); int GetGUID(ref Guid guidKey, out Guid pguidValue);
        int GetStringLength(ref Guid guidKey, out uint pcchLength); int GetString(ref Guid guidKey, IntPtr pwszValue, uint cchBufSize, out uint pcchLength);
        int GetAllocatedString(ref Guid guidKey, out IntPtr ppwszValue, out uint pcchLength);
        int GetBlobSize(ref Guid guidKey, out uint pcbBlobSize); int GetBlob(ref Guid guidKey, byte[] pBuf, uint cbBufSize, out uint pcbBlobSize);
        int GetAllocatedBlob(ref Guid guidKey, out IntPtr ppBuf, out uint pcbSize); int GetUnknown(ref Guid guidKey, ref Guid riid, out IntPtr ppv);
        int SetItem(ref Guid guidKey, IntPtr Value); int DeleteItem(ref Guid guidKey); int DeleteAllItems();
        int SetUINT32(ref Guid guidKey, uint unValue); int SetUINT64(ref Guid guidKey, ulong unValue);
        int SetDouble(ref Guid guidKey, double fValue); int SetGUID(ref Guid guidKey, ref Guid guidValue);
        int SetString(ref Guid guidKey, [MarshalAs(UnmanagedType.LPWStr)] string wszValue);
        int SetBlob(ref Guid guidKey, byte[] pBuf, uint cbBufSize); int SetUnknown(ref Guid guidKey, [MarshalAs(UnmanagedType.IUnknown)] object pUnknown);
        int LockStore(); int UnlockStore(); int GetCount(out uint pcItems); int GetItemByIndex(uint unIndex, out Guid pguidKey, IntPtr pValue);
        int CopyAllItems(IMFAttributes pDest);
    }
    [ComImport, InterfaceType(ComInterfaceType.InterfaceIsIUnknown), Guid("44ae0fa8-ea31-4109-8d2e-4cae4997c555")]
    public interface IMFMediaType : IMFAttributes {
        new int GetItem(ref Guid guidKey, IntPtr pValue); new int GetItemType(ref Guid guidKey, out int pType);
        new int CompareItem(ref Guid guidKey, IntPtr Value, out bool pbResult); new int Compare(IMFAttributes pTheirs, int MatchType, out bool pbResult);
        new int GetUINT32(ref Guid guidKey, out uint punValue); new int GetUINT64(ref Guid guidKey, out ulong punValue);
        new int GetDouble(ref Guid guidKey, out double pfValue); new int GetGUID(ref Guid guidKey, out Guid pguidValue);
        new int GetStringLength(ref Guid guidKey, out uint pcchLength); new int GetString(ref Guid guidKey, IntPtr pwszValue, uint cchBufSize, out uint pcchLength);
        new int GetAllocatedString(ref Guid guidKey, out IntPtr ppwszValue, out uint pcchLength);
        new int GetBlobSize(ref Guid guidKey, out uint pcbBlobSize); new int GetBlob(ref Guid guidKey, byte[] pBuf, uint cbBufSize, out uint pcbBlobSize);
        new int GetAllocatedBlob(ref Guid guidKey, out IntPtr ppBuf, out uint pcbSize); new int GetUnknown(ref Guid guidKey, ref Guid riid, out IntPtr ppv);
        new int SetItem(ref Guid guidKey, IntPtr Value); new int DeleteItem(ref Guid guidKey); new int DeleteAllItems();
        new int SetUINT32(ref Guid guidKey, uint unValue); new int SetUINT64(ref Guid guidKey, ulong unValue);
        new int SetDouble(ref Guid guidKey, double fValue); new int SetGUID(ref Guid guidKey, ref Guid guidValue);
        new int SetString(ref Guid guidKey, [MarshalAs(UnmanagedType.LPWStr)] string wszValue);
        new int SetBlob(ref Guid guidKey, byte[] pBuf, uint cbBufSize); new int SetUnknown(ref Guid guidKey, [MarshalAs(UnmanagedType.IUnknown)] object pUnknown);
        new int LockStore(); new int UnlockStore(); new int GetCount(out uint pcItems); new int GetItemByIndex(uint unIndex, out Guid pguidKey, IntPtr pValue);
        new int CopyAllItems(IMFAttributes pDest);
        int GetMajorType(out Guid pguidMajorType); int IsCompressedFormat(out bool pfCompressed);
        int IsEqual(IMFMediaType pIMediaType, out uint pdwFlags);
        int GetRepresentation(Guid guidRepresentation, out IntPtr ppvRepresentation); int FreeRepresentation(Guid guidRepresentation, IntPtr pvRepresentation);
    }
    [ComImport, InterfaceType(ComInterfaceType.InterfaceIsIUnknown), Guid("045FA593-8799-42b8-BC8D-8968C6453507")]
    public interface IMFMediaBuffer {
        int Lock(out IntPtr ppbBuffer, out int pcbMaxLength, out int pcbCurrentLength); int Unlock();
        int GetCurrentLength(out int pcbCurrentLength); int SetCurrentLength(int cbCurrentLength); int GetMaxLength(out int pcbMaxLength);
    }
    [ComImport, InterfaceType(ComInterfaceType.InterfaceIsIUnknown), Guid("c40a00f2-b93a-4d80-ae8c-5a1c634f58e4")]
    public interface IMFSample : IMFAttributes {
        new int GetItem(ref Guid guidKey, IntPtr pValue); new int GetItemType(ref Guid guidKey, out int pType);
        new int CompareItem(ref Guid guidKey, IntPtr Value, out bool pbResult); new int Compare(IMFAttributes pTheirs, int MatchType, out bool pbResult);
        new int GetUINT32(ref Guid guidKey, out uint punValue); new int GetUINT64(ref Guid guidKey, out ulong punValue);
        new int GetDouble(ref Guid guidKey, out double pfValue); new int GetGUID(ref Guid guidKey, out Guid pguidValue);
        new int GetStringLength(ref Guid guidKey, out uint pcchLength); new int GetString(ref Guid guidKey, IntPtr pwszValue, uint cchBufSize, out uint pcchLength);
        new int GetAllocatedString(ref Guid guidKey, out IntPtr ppwszValue, out uint pcchLength);
        new int GetBlobSize(ref Guid guidKey, out uint pcbBlobSize); new int GetBlob(ref Guid guidKey, byte[] pBuf, uint cbBufSize, out uint pcbBlobSize);
        new int GetAllocatedBlob(ref Guid guidKey, out IntPtr ppBuf, out uint pcbSize); new int GetUnknown(ref Guid guidKey, ref Guid riid, out IntPtr ppv);
        new int SetItem(ref Guid guidKey, IntPtr Value); new int DeleteItem(ref Guid guidKey); new int DeleteAllItems();
        new int SetUINT32(ref Guid guidKey, uint unValue); new int SetUINT64(ref Guid guidKey, ulong unValue);
        new int SetDouble(ref Guid guidKey, double fValue); new int SetGUID(ref Guid guidKey, ref Guid guidValue);
        new int SetString(ref Guid guidKey, [MarshalAs(UnmanagedType.LPWStr)] string wszValue);
        new int SetBlob(ref Guid guidKey, byte[] pBuf, uint cbBufSize); new int SetUnknown(ref Guid guidKey, [MarshalAs(UnmanagedType.IUnknown)] object pUnknown);
        new int LockStore(); new int UnlockStore(); new int GetCount(out uint pcItems); new int GetItemByIndex(uint unIndex, out Guid pguidKey, IntPtr pValue);
        new int CopyAllItems(IMFAttributes pDest);
        int GetSampleFlags(out uint pdwFlags); int SetSampleFlags(uint dwFlags);
        int GetSampleTime(out long phnsSampleTime); int SetSampleTime(long hnsSampleTime);
        int GetSampleDuration(out long phnsSampleDuration); int SetSampleDuration(long hnsSampleDuration);
        int GetBufferCount(out uint pdwCount); int GetBufferByIndex(uint dwIndex, out IMFMediaBuffer ppBuffer);
        int ConvertToContiguousBuffer(out IMFMediaBuffer ppBuffer); int AddBuffer(IMFMediaBuffer pBuffer);
        int RemoveBufferByIndex(uint dwIndex); int RemoveAllBuffers();
        int GetTotalLength(out uint pcbTotalLength); int CopyToBuffer(IMFMediaBuffer pBuffer);
    }
    [ComImport, InterfaceType(ComInterfaceType.InterfaceIsIUnknown), Guid("3137f1cd-fe5e-4805-a5d8-fb477448cb3d")]
    public interface IMFSinkWriter {
        int AddStream(IMFMediaType pTargetMediaType, out uint pdwStreamIndex);
        int SetInputMediaType(uint dwStreamIndex, IMFMediaType pInputMediaType, IMFAttributes pEncodingParameters);
        int BeginWriting(); int WriteSample(uint dwStreamIndex, IMFSample pSample);
        int SendStreamTick(uint dwStreamIndex, long llTimestamp); int PlaceMarker(uint dwStreamIndex, IntPtr pvContext);
        int NotifyEndOfSegment(uint dwStreamIndex); int Flush(uint dwStreamIndex); int DoFinalize();
        int GetServiceForStream(uint dwStreamIndex, ref Guid guidService, ref Guid riid, out IntPtr ppvObject);
        int GetStatistics(uint dwStreamIndex, IntPtr pStats);
    }
    [ComImport, InterfaceType(ComInterfaceType.InterfaceIsIUnknown), Guid("70ae66f2-c809-4e4f-8915-bdcb406b7993")]
    public interface IMFSourceReader {
        int GetStreamSelection(uint dwStreamIndex, out bool pfSelected); int SetStreamSelection(uint dwStreamIndex, bool fSelected);
        int GetNativeMediaType(uint dwStreamIndex, uint dwMediaTypeIndex, out IMFMediaType ppMediaType);
        int GetCurrentMediaType(uint dwStreamIndex, out IMFMediaType ppMediaType);
        int SetCurrentMediaType(uint dwStreamIndex, IntPtr pdwReserved, IMFMediaType pMediaType);
        int SetCurrentPosition(ref Guid guidTimeFormat, IntPtr varPosition);
        int ReadSample(uint dwStreamIndex, uint dwControlFlags, out uint pdwActualStreamIndex, out uint pdwStreamFlags, out long pllTimestamp, out IMFSample ppSample);
        int Flush(uint dwStreamIndex);
        int GetServiceForStream(uint dwStreamIndex, ref Guid guidService, ref Guid riid, out IntPtr ppvObject);
        int GetPresentationAttribute(uint dwStreamIndex, ref Guid guidAttribute, IntPtr pvarAttribute);
    }

    static Guid MF_MT_MAJOR_TYPE = new Guid("48eba18e-f8c9-4687-bf11-0a74c9f96a8f");
    static Guid MF_MT_SUBTYPE = new Guid("f7e34c9a-42e8-4714-b74b-cb29d72c35e5");
    static Guid MF_MT_AVG_BITRATE = new Guid("20332624-fb0d-4d9e-bd0d-cbf6786c102e");
    static Guid MF_MT_INTERLACE_MODE = new Guid("e2724bb8-e676-4806-b4b2-a8d6efb44ccd");
    static Guid MF_MT_FRAME_SIZE = new Guid("1652c33d-d6b2-4012-b834-72030849a37d");
    static Guid MF_MT_FRAME_RATE = new Guid("c459a2e8-3d2c-4e44-b132-fee5156c7bb0");
    static Guid MF_MT_PIXEL_ASPECT_RATIO = new Guid("c6376a1e-8d0a-4027-be45-6d9a0ad39bb6");
    static Guid MF_MT_MPEG2_PROFILE = new Guid("ad76a80b-2d5c-4e0b-b375-64e520137036");
    static Guid MF_MT_DEFAULT_STRIDE = new Guid("644b4e48-1e02-4516-b0eb-c01ca9d49ac6");
    static Guid MF_READWRITE_ENABLE_HARDWARE_TRANSFORMS = new Guid("a634a91c-82b4-41b9-a456-40387324fb20");
    static Guid MF_SOURCE_READER_ENABLE_VIDEO_PROCESSING = new Guid("fb394f3d-ccf1-42ee-bbb3-f9b845d5681d");
    static Guid MFMediaType_Video = new Guid("73646976-0000-0010-8000-00AA00389B71");
    static Guid MFVideoFormat_H264 = new Guid("34363248-0000-0010-8000-00AA00389B71");
    static Guid MFVideoFormat_RGB32 = new Guid(22, 0x0000, 0x0010, 0x80, 0x00, 0x00, 0xaa, 0x00, 0x38, 0x9b, 0x71);

    static ulong Pack(uint hi, uint lo) { return ((ulong)hi << 32) | lo; }

    static Color ClassColor(string cls) {
        if (cls == "part") return Color.FromArgb(34, 197, 94);       // green
        if (cls == "h1") return Color.FromArgb(250, 204, 21);        // yellow
        if (cls == "h2") return Color.FromArgb(56, 189, 248);        // sky cyan
        if (cls == "welding") return Color.FromArgb(239, 68, 68);    // red
        if (cls == "hammer") return Color.FromArgb(192, 132, 252);   // violet
        return Color.White;
    }

    static bool PointInPoly(Point[] poly, int x, int y) {
        bool inside = false;
        for (int i = 0, j = poly.Length - 1; i < poly.Length; j = i++) {
            if (((poly[i].Y > y) != (poly[j].Y > y)) &&
                (x < (poly[j].X - poly[i].X) * (double)(y - poly[i].Y) / (double)(poly[j].Y - poly[i].Y + 1e-9) + poly[i].X))
                inside = !inside;
        }
        return inside;
    }

    public static string Render(
        string inMp4, string outMp4,
        List<StationDef> stations,
        List<Point[]> ignorePolys,
        List<KeyframeDef> keyframes,
        int maxSeconds, int targetFps, string debugDir
    ) {
        int W = 1280, H = 720;
        // Precompute subsampled (stride=4 px) unmasked indices per station for ultra-fast live motion
        foreach (var st in stations) {
            var poly = st.ActPoly != null ? st.ActPoly : st.PartPoly;
            int minX = W, minY = H, maxX = 0, maxY = 0;
            foreach (var p in poly) {
                if (p.X < minX) minX = p.X; if (p.Y < minY) minY = p.Y;
                if (p.X > maxX) maxX = p.X; if (p.Y > maxY) maxY = p.Y;
            }
            minX = Math.Max(0, minX); minY = Math.Max(0, minY);
            maxX = Math.Min(W - 1, maxX); maxY = Math.Min(H - 1, maxY);
            for (int y = minY; y <= maxY; y += 4) {
                for (int x = minX; x <= maxX; x += 4) {
                    if (!PointInPoly(poly, x, y)) continue;
                    bool ignored = false;
                    for (int k = 0; k < ignorePolys.Count; k++) {
                        if (PointInPoly(ignorePolys[k], x, y)) { ignored = true; break; }
                    }
                    if (!ignored) st.SampleIndices.Add(y * W + x);
                }
            }
        }

        MFStartup(0x00020070, 0);
        IMFAttributes rattrs;
        MFCreateAttributes(out rattrs, 2);
        rattrs.SetUINT32(ref MF_SOURCE_READER_ENABLE_VIDEO_PROCESSING, 1);
        rattrs.SetUINT32(ref MF_READWRITE_ENABLE_HARDWARE_TRANSFORMS, 1);
        IMFSourceReader reader;
        int hrR = MFCreateSourceReaderFromURL(inMp4, rattrs, out reader);
        if (hrR != 0) throw new Exception("Reader open failed: " + hrR.ToString("X"));

        IMFMediaType decType;
        MFCreateMediaType(out decType);
        decType.SetGUID(ref MF_MT_MAJOR_TYPE, ref MFMediaType_Video);
        decType.SetGUID(ref MF_MT_SUBTYPE, ref MFVideoFormat_RGB32);
        reader.SetCurrentMediaType(0xFFFFFFFC, IntPtr.Zero, decType);

        IMFAttributes wattrs;
        MFCreateAttributes(out wattrs, 1);
        wattrs.SetUINT32(ref MF_READWRITE_ENABLE_HARDWARE_TRANSFORMS, 1);
        IMFSinkWriter writer;
        int hrW = MFCreateSinkWriterFromURL(outMp4, IntPtr.Zero, wattrs, out writer);
        if (hrW != 0) throw new Exception("Writer open failed: " + hrW.ToString("X"));

        IMFMediaType outType;
        MFCreateMediaType(out outType);
        outType.SetGUID(ref MF_MT_MAJOR_TYPE, ref MFMediaType_Video);
        outType.SetGUID(ref MF_MT_SUBTYPE, ref MFVideoFormat_H264);
        outType.SetUINT32(ref MF_MT_AVG_BITRATE, 3200000);
        outType.SetUINT32(ref MF_MT_INTERLACE_MODE, 2);
        outType.SetUINT64(ref MF_MT_FRAME_SIZE, Pack((uint)W, (uint)H));
        outType.SetUINT64(ref MF_MT_FRAME_RATE, Pack((uint)targetFps, 1));
        outType.SetUINT64(ref MF_MT_PIXEL_ASPECT_RATIO, Pack(1, 1));
        outType.SetUINT32(ref MF_MT_MPEG2_PROFILE, 77);
        uint streamIdx;
        writer.AddStream(outType, out streamIdx);

        IMFMediaType inType;
        MFCreateMediaType(out inType);
        inType.SetGUID(ref MF_MT_MAJOR_TYPE, ref MFMediaType_Video);
        inType.SetGUID(ref MF_MT_SUBTYPE, ref MFVideoFormat_RGB32);
        inType.SetUINT32(ref MF_MT_INTERLACE_MODE, 2);
        inType.SetUINT64(ref MF_MT_FRAME_SIZE, Pack((uint)W, (uint)H));
        inType.SetUINT64(ref MF_MT_FRAME_RATE, Pack((uint)targetFps, 1));
        inType.SetUINT64(ref MF_MT_PIXEL_ASPECT_RATIO, Pack(1, 1));
        inType.SetUINT32(ref MF_MT_DEFAULT_STRIDE, (uint)(W * 4));
        writer.SetInputMediaType(streamIdx, inType, null);
        writer.BeginWriting();

        int bytes = W * H * 4;
        byte[] rawBuf = new byte[bytes];
        byte[] prevLuma = null;
        byte[] curLuma = new byte[W * H];
        long stepHns = 10000000L / targetFps; // 200ms at 5fps
        long nextCaptureHns = 0;
        long maxHns = (long)maxSeconds * 10000000L;
        long outPts = 0;
        int writtenFrames = 0;
        double dtSec = 1.0 / targetFps;

        Font fTitle = new Font("Segoe UI", 11, FontStyle.Bold);
        Font fBadge = new Font("Segoe UI", 9, FontStyle.Bold);
        Font fBBox  = new Font("Segoe UI", 9, FontStyle.Bold);
        Font fSmall = new Font("Segoe UI", 8, FontStyle.Bold);
        Pen dashGrey = new Pen(Color.FromArgb(140, 200, 210, 220), 1.5f) { DashStyle = DashStyle.Dash };
        Pen dashAct  = new Pen(Color.FromArgb(200, 250, 204, 21), 1.5f) { DashStyle = DashStyle.Dash };
        Pen dashMot  = new Pen(Color.FromArgb(190, 56, 189, 248), 1.5f) { DashStyle = DashStyle.Dash };

        while (true) {
            uint act, flags; long ts; IMFSample smp;
            int hr = reader.ReadSample(0xFFFFFFFC, 0, out act, out flags, out ts, out smp);
            if ((flags & 1) != 0) break;
            if (smp == null) continue;
            if (ts >= maxHns) { Marshal.ReleaseComObject(smp); break; }
            if (ts < nextCaptureHns) { Marshal.ReleaseComObject(smp); continue; }
            nextCaptureHns += stepHns;

            IMFMediaBuffer rbuf;
            smp.ConvertToContiguousBuffer(out rbuf);
            IntPtr rp; int rmax, rcur;
            rbuf.Lock(out rp, out rmax, out rcur);
            Marshal.Copy(rp, rawBuf, 0, Math.Min(rcur, bytes));
            rbuf.Unlock();
            Marshal.ReleaseComObject(rbuf);
            Marshal.ReleaseComObject(smp);

            double curSec = ts / 10000000.0;

            // Compute fast luma array (for motion & arc detection)
            for (int idx = 0; idx < W * H; idx++) {
                int p4 = idx * 4;
                curLuma[idx] = (byte)((rawBuf[p4] + rawBuf[p4 + 1] * 2 + rawBuf[p4 + 2]) >> 2);
            }

            // Update motion and idle state machine per station
            foreach (var st in stations) {
                int changed = 0;
                int bright = 0;
                int mMinX = W, mMinY = H, mMaxX = 0, mMaxY = 0;
                var idxs = st.SampleIndices;
                for (int i = 0; i < idxs.Count; i++) {
                    int px = idxs[i];
                    if (curLuma[px] > 240) bright++;
                    if (prevLuma != null) {
                        int d = curLuma[px] - prevLuma[px];
                        if (d < 0) d = -d;
                        if (d > 18) {
                            changed++;
                            int x = px % W, y = px / W;
                            if (x < mMinX) mMinX = x; if (x > mMaxX) mMaxX = x;
                            if (y < mMinY) mMinY = y; if (y > mMaxY) mMaxY = y;
                        }
                    }
                }
                double pct = idxs.Count > 0 ? (changed * 100.0 / idxs.Count) : 0.0;
                st.SmoothMotion = prevLuma == null ? pct : (0.35 * pct + 0.65 * st.SmoothMotion);
                st.ArcActive = (st.Id == "station_1" && bright > 110);
                bool rawActive = (st.SmoothMotion >= 1.3) || st.ArcActive;
                if (rawActive) {
                    st.ActiveStreakSec += dtSec;
                    if (st.IdleSec < 5.0 || st.ActiveStreakSec >= 1.2 || st.ArcActive) {
                        st.IdleSec = 0.0;
                    } else {
                        st.IdleSec += dtSec;
                    }
                } else {
                    st.ActiveStreakSec = 0.0;
                    st.IdleSec += dtSec;
                }
                if (st.IdleSec >= 60.0) st.TotalIdleSec += dtSec;
                else st.TotalWorkSec += dtSec; // <60s grace per manager rule
                if (changed >= 6 && mMaxX > mMinX + 8 && mMaxY > mMinY + 8) {
                    st.MotionBlob = new Rectangle(Math.Max(0, mMinX - 8), Math.Max(0, mMinY - 8),
                                                  Math.Min(W - 1, mMaxX + 8) - Math.Max(0, mMinX - 8),
                                                  Math.Min(H - 1, mMaxY + 8) - Math.Max(0, mMinY - 8));
                } else {
                    st.MotionBlob = Rectangle.Empty;
                }
            }
            if (prevLuma == null) prevLuma = new byte[W * H];
            Buffer.BlockCopy(curLuma, 0, prevLuma, 0, W * H);

            // Check active verified BBox keyframe
            KeyframeDef activeKf = null;
            foreach (var kf in keyframes) {
                if (curSec >= kf.StartSec && curSec <= kf.EndSec) { activeKf = kf; break; }
            }

            // Draw overlays onto Bitmap backed by rawBuf
            using (var bmp = new Bitmap(W, H, PixelFormat.Format32bppRgb)) {
                var bd = bmp.LockBits(new Rectangle(0, 0, W, H), ImageLockMode.WriteOnly, PixelFormat.Format32bppRgb);
                Marshal.Copy(rawBuf, 0, bd.Scan0, bytes);
                bmp.UnlockBits(bd);

                using (var g = Graphics.FromImage(bmp)) {
                    g.SmoothingMode = SmoothingMode.AntiAlias;

                    // 1. Ignore Masks (subtle dashed grey)
                    for (int k = 0; k < ignorePolys.Count; k++) {
                        if (k == 0) continue; // don't box timestamp_clock at top-left
                        g.DrawPolygon(dashGrey, ignorePolys[k]);
                    }
                    // Label central silver exhaust duct mask cleanly
                    g.FillRectangle(new SolidBrush(Color.FromArgb(180, 30, 35, 45)), 572, 210, 96, 17);
                    g.DrawString("MASKED DUCT", fSmall, Brushes.LightGray, 575, 211);

                    // 2. All 8 Station Polygons + Status Pills
                    foreach (var st in stations) {
                        Color stCol;
                        string stState;
                        if (st.ArcActive) {
                            stCol = Color.FromArgb(249, 115, 22); // bright orange for arc weld
                            stState = "WELD";
                        } else if (st.IdleSec < 0.8) {
                            stCol = Color.FromArgb(34, 197, 94);  // green WORKING
                            stState = "WORK";
                        } else if (st.IdleSec < 60.0) {
                            stCol = Color.FromArgb(245, 158, 11); // amber PAUSE (<60s)
                            stState = string.Format("PAUSE {0:0}s", st.IdleSec);
                        } else {
                            stCol = Color.FromArgb(239, 68, 68);  // red IDLE (>60s)
                            stState = "IDLE";
                        }
                        if (st.ActPoly != null) g.DrawPolygon(dashAct, st.ActPoly);
                        using (var pen = new Pen(stCol, st.Id == "station_1" ? 3f : 2f)) {
                            g.DrawPolygon(pen, st.PartPoly);
                        }
                        string badgeTxt = string.Format("{0}: {1} ({2:0.0}%)", st.ShortTag, stState, st.SmoothMotion);
                        var tsz = g.MeasureString(badgeTxt, fBadge);
                        int bx = Math.Min(W - (int)tsz.Width - 10, Math.Max(4, st.BadgePos.X));
                        int by = Math.Min(675 - (int)tsz.Height, Math.Max(48, st.BadgePos.Y));
                        g.FillRectangle(new SolidBrush(Color.FromArgb(205, 12, 16, 24)), bx, by, tsz.Width + 6, tsz.Height + 2);
                        g.DrawRectangle(new Pen(stCol, 1.5f), bx, by, tsz.Width + 6, tsz.Height + 2);
                        g.DrawString(badgeTxt, fBadge, new SolidBrush(stCol), bx + 3, by + 1);

                        // Dynamic motion blob inside active stations (when not obscured by keyframe manual boxes on S1)
                        if (st.MotionBlob != Rectangle.Empty && !(activeKf != null && st.Id == "station_1")) {
                            g.DrawRectangle(dashMot, st.MotionBlob);
                        }
                    }

                    // 3. Verified BBox + Class + Trust Score Overlay on Station 1 keyframes
                    if (activeKf != null) {
                        string kfBanner = string.Format("REF LABEL + TRUST PREVIEW ({0}) | Pre-Training Manual Keyframe", activeKf.Label);
                        var ksz = g.MeasureString(kfBanner, fBadge);
                        g.FillRectangle(new SolidBrush(Color.FromArgb(225, 20, 45, 30)), 688, 386, ksz.Width + 8, 20);
                        g.DrawRectangle(new Pen(Color.LimeGreen, 1.5f), 688, 386, ksz.Width + 8, 20);
                        g.DrawString(kfBanner, fBadge, Brushes.LightGreen, 692, 388);

                        bool hasWeld = false;
                        foreach (var wb in activeKf.Boxes) { if (wb.Cls == "welding") { hasWeld = true; break; } }
                        foreach (var b in activeKf.Boxes) {
                            Color bc = ClassColor(b.Cls);
                            using (var bp = new Pen(bc, 2.2f)) {
                                g.DrawRectangle(bp, b.X1, b.Y1, b.X2 - b.X1, b.Y2 - b.Y1);
                            }
                            string lbl = string.Format("{0} | {1:0.00}", b.Cls, b.Trust);
                            var lsz = g.MeasureString(lbl, fBBox);
                            int lx = b.X1;
                            int ly = Math.Max(46, b.Y1 - (int)lsz.Height - 2);
                            if (b.Cls == "hammer" || b.Cls == "h2") ly = Math.Min(660, b.Y1 + 2);
                            if (b.Cls == "part" && hasWeld) { lx = b.X2 - (int)lsz.Width - 6; ly = b.Y1 + 2; }
                            g.FillRectangle(new SolidBrush(Color.FromArgb(225, bc.R, bc.G, bc.B)), lx, ly, lsz.Width + 4, lsz.Height);
                            g.DrawString(lbl, fBBox, Brushes.Black, lx + 2, ly);
                        }
                    }

                    // 4. Top Header Bar (to the right of Hikvision clock x=0..265)
                    g.FillRectangle(new SolidBrush(Color.FromArgb(215, 12, 17, 28)), 268, 6, 1006, 38);
                    g.DrawRectangle(new Pen(Color.FromArgb(140, 56, 189, 248), 1f), 268, 6, 1006, 38);
                    g.DrawString("DINEX POC-2 DEMO | Full 8-Station View | Live Motion + Working/Idle (>60s) | Ref BBox Classes: part, h1, h2, welding, hammer + Trust", fTitle, Brushes.White, 276, 14);

                    // 5. Bottom 8-Station Live Summary Ticker
                    g.FillRectangle(new SolidBrush(Color.FromArgb(225, 10, 14, 22)), 6, 682, 1268, 32);
                    int xCur = 12;
                    foreach (var st in stations) {
                        string seg = string.Format("{0}: W{1:0} I{2:0}s", st.ShortTag, st.TotalWorkSec, st.TotalIdleSec);
                        Color sc = st.IdleSec >= 60.0 ? Color.Salmon : Color.LightGreen;
                        g.DrawString(seg, fSmall, new SolidBrush(sc), xCur, 690);
                        xCur += 108;
                    }
                    int mm = (int)curSec / 60, ss = (int)curSec % 60;
                    string clk = string.Format("DEMO {0:00}:{1:00}/{2:00}:{3:00} | Keyframes: 0:00 0:30 1:30 2:25 3:00 4:00", mm, ss, maxSeconds / 60, maxSeconds % 60);
                    g.DrawString(clk, fSmall, Brushes.Cyan, 885, 690);
                }

                // Dump requested debug PNGs (15s and 30s)
                if (!string.IsNullOrEmpty(debugDir)) {
                    if (Math.Abs(curSec - 30.0) < 0.11 || Math.Abs(curSec - 145.0) < 0.11 || Math.Abs(curSec - 240.0) < 0.11) {
                        string dp = Path.Combine(debugDir, string.Format("preview_t{0:000}.jpg", (int)Math.Round(curSec)));
                        bmp.Save(dp, ImageFormat.Jpeg);
                    }
                }

                // Copy edited bitmap back and encode to IMFSinkWriter
                var bd2 = bmp.LockBits(new Rectangle(0, 0, W, H), ImageLockMode.ReadOnly, PixelFormat.Format32bppRgb);
                IMFMediaBuffer wbuf;
                MFCreateMemoryBuffer(bytes, out wbuf);
                IntPtr wp; int wmax, wcur;
                wbuf.Lock(out wp, out wmax, out wcur);
                Marshal.Copy(bd2.Scan0, rawBuf, 0, bytes);
                Marshal.Copy(rawBuf, 0, wp, bytes);
                wbuf.Unlock();
                wbuf.SetCurrentLength(bytes);
                bmp.UnlockBits(bd2);

                IMFSample wsmp;
                MFCreateSample(out wsmp);
                wsmp.AddBuffer(wbuf);
                wsmp.SetSampleTime(outPts);
                wsmp.SetSampleDuration(stepHns);
                writer.WriteSample(streamIdx, wsmp);
                Marshal.ReleaseComObject(wsmp);
                Marshal.ReleaseComObject(wbuf);

                outPts += stepHns;
                writtenFrames++;
            }
        }

        writer.DoFinalize();
        Marshal.ReleaseComObject(writer);
        Marshal.ReleaseComObject(reader);
        MFShutdown();

        return string.Format("DONE frames={0} duration_sec={1:F1} size_mb={2:F2}",
            writtenFrames, outPts / 10000000.0, new FileInfo(outMp4).Length / (1024.0 * 1024.0));
    }
}
"@

Add-Type -TypeDefinition $cs -ReferencedAssemblies System.Drawing

# Convert stations_roi.json & keyframes into C# objects
$stList = New-Object 'System.Collections.Generic.List[StationDef]'
$badgePositions = @{
    "station_1" = @(840, 612)
    "station_2" = @(935, 345)
    "station_3" = @(855, 235)
    "station_4" = @(818, 130)
    "station_5" = @(135, 195)
    "station_6" = @(325, 76)
    "station_7" = @(570, 50)
    "station_8" = @(245, 538)
}

foreach ($stKey in ($roi.stations.PSObject.Properties.Name | Sort-Object)) {
    $stObj = $roi.stations.$stKey
    $sd = New-Object StationDef
    $sd.Id = $stKey
    $sd.ShortTag = $stKey.Replace("station_", "S")
    $pts = New-Object 'System.Collections.Generic.List[System.Drawing.Point]'
    foreach ($p in $stObj.part_roi) {
        $pts.Add([System.Drawing.Point]::new([int][Math]::Round($p[0]*$w), [int][Math]::Round($p[1]*$h)))
    }
    $sd.PartPoly = $pts.ToArray()
    if ($stObj.PSObject.Properties.Name -contains "activity_roi") {
        $apts = New-Object 'System.Collections.Generic.List[System.Drawing.Point]'
        foreach ($p in $stObj.activity_roi) {
            $apts.Add([System.Drawing.Point]::new([int][Math]::Round($p[0]*$w), [int][Math]::Round($p[1]*$h)))
        }
        $sd.ActPoly = $apts.ToArray()
    }
    $bp = $badgePositions[$stKey]
    $sd.BadgePos = [System.Drawing.Point]::new($bp[0], $bp[1])
    $stList.Add($sd)
}

$igList = New-Object 'System.Collections.Generic.List[System.Drawing.Point[]]'
foreach ($ig in $roi.ignore_masks) {
    $pts = New-Object 'System.Collections.Generic.List[System.Drawing.Point]'
    foreach ($p in $ig.points_norm) {
        $pts.Add([System.Drawing.Point]::new([int][Math]::Round($p[0]*$w), [int][Math]::Round($p[1]*$h)))
    }
    $igList.Add($pts.ToArray())
}

$kfList = New-Object 'System.Collections.Generic.List[KeyframeDef]'
foreach ($kf in $keyframes) {
    $kd = New-Object KeyframeDef
    $kd.StartSec = $kf.startSec; $kd.EndSec = $kf.endSec; $kd.Label = $kf.label
    foreach ($b in $kf.boxes) {
        $bd = New-Object BBoxDef
        $bd.Cls = $b.cls; $bd.X1 = $b.x1; $bd.Y1 = $b.y1; $bd.X2 = $b.x2; $bd.Y2 = $b.y2; $bd.Trust = $b.trust
        $kd.Boxes.Add($bd)
    }
    $kfList.Add($kd)
}

$t0 = Get-Date
$res = [Dinex5MinDemoRenderer]::Render($InputMp4, $OutputMp4, $stList, $igList, $kfList, $MaxSeconds, $TargetFps, $DebugDir)
$el = ((Get-Date) - $t0).TotalSeconds
Write-Output "$res elapsed_sec=$([Math]::Round($el,1))"
foreach ($st in $stList) {
    Write-Output ("{0}: Work={1:F1}s Idle={2:F1}s" -f $st.ShortTag, $st.TotalWorkSec, $st.TotalIdleSec)
}
