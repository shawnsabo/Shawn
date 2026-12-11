# Keep ONNX Runtime classes
-keep class ai.onnxruntime.** { *; }

# Keep WebView @JavascriptInterface callbacks
-keepattributes JavascriptInterface
-keepclassmembers class * {
    @android.webkit.JavascriptInterface <methods>;
}

# Keep PDFBox Android internals
-keep class com.tom_roush.pdfbox.** { *; }
-dontwarn org.bouncycastle.**
-dontwarn java.awt.**
