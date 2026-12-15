package com.cctr.export.core

import android.content.ContentValues
import android.content.Context
import android.content.res.Configuration
import android.graphics.RectF
import android.graphics.pdf.PdfDocument
import android.os.Build
import android.os.Environment
import android.os.Handler
import android.os.Looper
import android.provider.MediaStore
import android.util.DisplayMetrics
import android.view.View
import android.webkit.JavascriptInterface
import android.webkit.WebResourceRequest
import android.webkit.WebResourceResponse
import android.webkit.WebSettings
import android.webkit.WebView
import android.webkit.WebViewClient
import com.tom_roush.pdfbox.android.PDFBoxResourceLoader
import com.tom_roush.pdfbox.io.MemoryUsageSetting
import com.tom_roush.pdfbox.multipdf.PDFMergerUtility
import com.tom_roush.pdfbox.pdmodel.PDDocument
import com.tom_roush.pdfbox.text.PDFTextStripper
import kotlinx.coroutines.CancellableContinuation
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.NonCancellable
import kotlinx.coroutines.async
import kotlinx.coroutines.awaitAll
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.delay
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.suspendCancellableCoroutine
import kotlinx.coroutines.sync.Semaphore
import kotlinx.coroutines.sync.withPermit
import kotlinx.coroutines.withContext
import okhttp3.ConnectionPool
import okhttp3.Dispatcher
import okhttp3.OkHttpClient
import okhttp3.Request
import org.json.JSONArray
import org.json.JSONObject
import java.io.ByteArrayInputStream
import java.io.File
import java.io.FileInputStream
import java.io.FileOutputStream
import java.io.IOException
import java.nio.charset.StandardCharsets
import java.security.DigestInputStream
import java.security.MessageDigest
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicInteger
import java.util.zip.Deflater
import java.util.zip.ZipEntry
import java.util.zip.ZipOutputStream
import kotlin.coroutines.resume
import kotlin.coroutines.resumeWithException
import kotlin.math.ceil
import kotlin.math.roundToInt

class PdfAndZipExporter(private val context: Context) {

    companion object {
        // A4 (72 DPI): 595 x 842 pt；四周 18mm 留白 = 51pt，可打印宽度 493pt（对应 658 CSS px @96dpi）
        private const val CSS_VIEW_WIDTH_PX = 658
        private const val PDF_PAGE_W = 595
        private const val PDF_PAGE_H = 842
        private const val MARGIN_PT = 51f
        private const val CONTENT_W_PT = PDF_PAGE_W - MARGIN_PT * 2f
        private const val CONTENT_H_PT = PDF_PAGE_H - MARGIN_PT * 2f
        private const val MAX_CSS_SLICE_PX = 950
        private const val PAGES_PER_FRAME_BATCH = 1
        private const val FRAME_YIELD_DELAY_MS = 12L
        private const val RENDER_TIMEOUT_MS = 60_000L

        private const val COMPUTE_BREAKS_JS = """
            (function() {
              const dpr = window.devicePixelRatio || 1;
              const totalH = Math.ceil(document.documentElement.scrollHeight || document.body.scrollHeight);
              const maxPageH = $MAX_CSS_SLICE_PX;
              const smartPag = document.body.getAttribute('data-smart-pagination') !== '0';
              const atomicRanges = [];
              const forcedBreaks = new Set();

              if (smartPag) {
                const articles = Array.from(document.querySelectorAll('article'));
                for (const art of articles) {
                  const r = art.getBoundingClientRect();
                  const top = Math.max(0, Math.floor(r.top + window.scrollY));
                  const bot = Math.min(totalH, Math.ceil(r.bottom + window.scrollY));
                  if (bot - top <= maxPageH) {
                    atomicRanges.push([top, bot]);
                  } else {
                    forcedBreaks.add(bot);
                  }
                }

                // h2 与其紧随的常规小题绑定，不单独留在页尾
                for (const h2 of document.querySelectorAll('h2')) {
                  const next = h2.nextElementSibling;
                  if (next && next.tagName === 'ARTICLE') {
                    const hr = h2.getBoundingClientRect();
                    const nr = next.getBoundingClientRect();
                    const spanTop = Math.max(0, Math.floor(hr.top + window.scrollY));
                    const spanBot = Math.min(totalH, Math.ceil(nr.bottom + window.scrollY));
                    if (spanBot - spanTop <= maxPageH) {
                      atomicRanges.push([spanTop, spanBot]);
                    }
                  }
                }
              }

              const candidates = new Set([0, totalH]);
              const nodes = document.querySelectorAll('h1, h2, h3, p, div.option, div.label, article, img, tr');
              for (const n of nodes) {
                const r = n.getBoundingClientRect();
                if (r.height > 0) {
                  candidates.add(Math.max(0, Math.floor(r.top + window.scrollY)));
                  candidates.add(Math.min(totalH, Math.ceil(r.bottom + window.scrollY)));
                }
              }
              for (const fb of forcedBreaks) candidates.add(fb);

              const isInsideAtomic = (y) => {
                for (const [at, ab] of atomicRanges) {
                  if (y > at + 1 && y < ab - 1) return true;
                }
                return false;
              };

              const sorted = Array.from(candidates)
                .filter(y => !isInsideAtomic(y))
                .sort((a, b) => a - b);

              const breaks = [0];
              let cur = 0;
              while (cur < totalH) {
                let forcedNext = -1;
                for (const fb of forcedBreaks) {
                  if (fb > cur + 10 && fb <= cur + maxPageH) {
                    if (forcedNext === -1 || fb < forcedNext) forcedNext = fb;
                  }
                }
                if (forcedNext !== -1) {
                  breaks.push(forcedNext);
                  cur = forcedNext;
                  continue;
                }

                const limit = cur + maxPageH;
                if (limit >= totalH) {
                  breaks.push(totalH);
                  break;
                }
                let best = -1;
                for (let i = sorted.length - 1; i >= 0; i--) {
                  if (sorted[i] > cur + 20 && sorted[i] <= limit) {
                    best = sorted[i];
                    break;
                  }
                }
                if (best <= cur) best = limit;
                breaks.push(best);
                cur = best;
              }
              return JSON.stringify({ totalH: totalH, breaks: breaks, dpr: dpr });
            })()
        """
    }

    private val mainHandler = Handler(Looper.getMainLooper())

    @OptIn(ExperimentalCoroutinesApi::class)
    private val nativeBgDispatcher = Dispatchers.Default.limitedParallelism(2)

    private val imageHttp = OkHttpClient.Builder()
        .dispatcher(Dispatcher().apply {
            maxRequests = 16
            maxRequestsPerHost = 6
        })
        .connectionPool(ConnectionPool(4, 90, TimeUnit.SECONDS))
        .connectTimeout(15, TimeUnit.SECONDS)
        .readTimeout(30, TimeUnit.SECONDS)
        .followRedirects(true)
        .build()

    fun evictIdleConnections() {
        runCatching { imageHttp.connectionPool.evictAll() }
    }

    data class CachedImage(
        val file: File,
        val mime: String
    )

    private inner class WebViewRenderSession(
        private val webView: WebView,
        private val density: Float,
        private val cachedImages: Map<String, CachedImage>
    ) : AutoCloseable {
        private var currentToken = 0
        private var evalStartedForToken = -1
        private var activeCont: CancellableContinuation<PdfDocument>? = null
        private var activeTimeout: Runnable? = null
        private var closed = false

        init {
            val bridge = object {
                @JavascriptInterface
                fun onRenderReady(token: Int, payload: String) {
                    mainHandler.post { handleRenderReady(token, payload) }
                }
            }
            webView.addJavascriptInterface(bridge, "__cctrBridge")
            webView.webViewClient = object : WebViewClient() {
                override fun shouldInterceptRequest(view: WebView?, request: WebResourceRequest?): WebResourceResponse? {
                    val uri = request?.url ?: return null
                    val scheme = uri.scheme?.lowercase().orEmpty()
                    if (scheme == "data" || scheme == "about") return null
                    if (scheme == "https" || scheme == "http") {
                        val rawUrl = uri.toString()
                        val norm = Integrity.normalizeAllowedImageUrl(rawUrl)
                        if (norm != null) {
                            val cached = cachedImages[norm]
                            if (cached != null && cached.file.isFile) {
                                return runCatching {
                                    WebResourceResponse(cached.mime, null, FileInputStream(cached.file))
                                }.getOrNull()
                            }
                            return null
                        }
                    }
                    return WebResourceResponse("text/plain", "utf-8", ByteArrayInputStream(ByteArray(0)))
                }

                override fun onPageFinished(view: WebView?, url: String?) {
                    val token = currentToken
                    if (closed || activeCont == null || url == "about:blank") return
                    if (evalStartedForToken == token) return
                    evalStartedForToken = token
                    val script = """
                        (async function(t) {
                          try {
                            const verifyRaw = await (${Integrity.VERIFY_AND_SLICE_JS.trim()});
                            const verifyObj = JSON.parse(verifyRaw);
                            if (!verifyObj || !verifyObj.ok) {
                              window.__cctrBridge.onRenderReady(t, verifyRaw);
                              return;
                            }
                            const brkRaw = (${COMPUTE_BREAKS_JS.trim()});
                            const brkObj = JSON.parse(brkRaw);
                            window.__cctrBridge.onRenderReady(t, JSON.stringify({
                              ok: true,
                              totalH: brkObj.totalH,
                              breaks: brkObj.breaks,
                              dpr: brkObj.dpr
                            }));
                          } catch (e) {
                            window.__cctrBridge.onRenderReady(t, JSON.stringify({ ok: false, error: String(e) }));
                          }
                        })($token);
                    """.trimIndent()
                    webView.evaluateJavascript(script, null)
                }
            }
        }

        private fun cancelTimeout() {
            activeTimeout?.let { mainHandler.removeCallbacks(it) }
            activeTimeout = null
        }

        private fun failActive(token: Int, message: String) {
            if (token != currentToken) return
            cancelTimeout()
            val cont = activeCont
            activeCont = null
            if (cont != null && cont.isActive) {
                cont.resumeWithException(IllegalStateException(message))
            }
        }

        private fun handleRenderReady(token: Int, payload: String) {
            if (closed || token != currentToken) return
            val cont = activeCont ?: return
            if (!cont.isActive) {
                cancelTimeout()
                activeCont = null
                return
            }

            val obj = runCatching { JSONObject(payload) }.getOrNull()
            if (obj == null || !obj.optBoolean("ok", false)) {
                val msg = obj?.optString("error").orEmpty().ifBlank { "PDF 内容完整性校验失败" }
                failActive(token, msg)
                return
            }

            val cssTotalH = obj.optDouble("totalH", 800.0).coerceAtLeast(100.0)
            val dpr = obj.optDouble("dpr", density.toDouble()).toFloat().coerceAtLeast(1f)
            val physW = (CSS_VIEW_WIDTH_PX * dpr).roundToInt()
            val physTotalH = ceil(cssTotalH * dpr).toInt().coerceAtLeast(100)
            val arr = obj.optJSONArray("breaks") ?: JSONArray(listOf(0, cssTotalH.toInt()))
            val cssBreaks = List(arr.length()) { idx -> arr.optDouble(idx) }

            webView.measure(
                View.MeasureSpec.makeMeasureSpec(physW, View.MeasureSpec.EXACTLY),
                View.MeasureSpec.makeMeasureSpec(physTotalH, View.MeasureSpec.EXACTLY)
            )
            webView.layout(0, 0, physW, physTotalH)
            val pdfScale = CONTENT_W_PT / physW.toFloat()

            val doc = PdfDocument()
            var pageNumber = 0

            fun drawBatch(startIdx: Int) {
                if (closed || token != currentToken || !cont.isActive) {
                    runCatching { doc.close() }
                    return
                }
                try {
                    val endIdx = minOf(startIdx + PAGES_PER_FRAME_BATCH, cssBreaks.size - 1)
                    for (i in startIdx until endIdx) {
                        val physTop = (cssBreaks[i] * dpr).toFloat()
                        val physBottom = ceil(cssBreaks[i + 1] * dpr).toFloat()
                        val slicePhysH = (physBottom - physTop).coerceAtMost(CONTENT_H_PT / pdfScale)
                        if (slicePhysH <= 1f) continue
                        pageNumber++
                        val pageInfo = PdfDocument.PageInfo.Builder(PDF_PAGE_W, PDF_PAGE_H, pageNumber).create()
                        val page = doc.startPage(pageInfo)
                        val c = page.canvas
                        c.save()
                        c.translate(MARGIN_PT, MARGIN_PT)
                        c.scale(pdfScale, pdfScale)
                        c.clipRect(RectF(0f, 0f, physW.toFloat(), slicePhysH))
                        c.translate(0f, -physTop)
                        webView.draw(c)
                        c.restore()
                        doc.finishPage(page)
                    }
                    if (endIdx < cssBreaks.size - 1) {
                        // 每绘制 1 页即让出主线程 12ms，避免阻塞 Compose 与输入响应
                        mainHandler.postDelayed({ drawBatch(endIdx) }, FRAME_YIELD_DELAY_MS)
                    } else {
                        cancelTimeout()
                        activeCont = null
                        if (cont.isActive) {
                            cont.resume(doc)
                        } else {
                            runCatching { doc.close() }
                        }
                    }
                } catch (e: Exception) {
                    runCatching { doc.close() }
                    failActive(token, "PDF 生成失败: ${e.message}")
                }
            }

            drawBatch(0)
        }

        suspend fun renderHtmlToPdfDocument(html: String): PdfDocument = suspendCancellableCoroutine { cont ->
            mainHandler.post {
                if (closed) {
                    if (cont.isActive) cont.resumeWithException(IllegalStateException("渲染会话已关闭"))
                    return@post
                }
                cancelTimeout()
                val token = ++currentToken
                evalStartedForToken = -1
                activeCont = cont

                val timeout = Runnable { failActive(token, "图片解码或排版校验超时") }
                activeTimeout = timeout
                mainHandler.postDelayed(timeout, RENDER_TIMEOUT_MS)

                cont.invokeOnCancellation {
                    mainHandler.post {
                        if (token == currentToken) {
                            cancelTimeout()
                            activeCont = null
                            runCatching { webView.stopLoading() }
                        }
                    }
                }

                // 关键：加载下一分段前必须将 WebView 高度重置回初始 viewport，防止上一块 scrollHeight 污染
                val initPhysW = (CSS_VIEW_WIDTH_PX * density).roundToInt()
                val initPhysH = (900f * density).roundToInt()
                webView.measure(
                    View.MeasureSpec.makeMeasureSpec(initPhysW, View.MeasureSpec.EXACTLY),
                    View.MeasureSpec.makeMeasureSpec(initPhysH, View.MeasureSpec.EXACTLY)
                )
                webView.layout(0, 0, initPhysW, initPhysH)
                webView.scrollTo(0, 0)
                webView.loadDataWithBaseURL("https://cctrcloud.net/", html, "text/html", "utf-8", null)
            }
        }

        override fun close() {
            mainHandler.post {
                if (closed) return@post
                closed = true
                cancelTimeout()
                activeCont = null
                runCatching {
                    webView.stopLoading()
                    webView.removeJavascriptInterface("__cctrBridge")
                    webView.loadUrl("about:blank")
                    webView.clearHistory()
                    webView.clearCache(true)
                    webView.clearFormData()
                    webView.removeAllViews()
                    webView.destroy()
                }
            }
        }
    }

    private suspend fun createWebViewSession(cachedImages: Map<String, CachedImage>): WebViewRenderSession =
        suspendCancellableCoroutine { cont ->
            mainHandler.post {
                try {
                    val appCtx = context.applicationContext
                    // 离屏光栅化降采样至 1.5x (240 dpi)，相比真机 3.5x-4x 减少 5-7 倍像素面积
                    val lowDpiCtx = runCatching {
                        val cfg = Configuration(appCtx.resources.configuration).apply {
                            densityDpi = DisplayMetrics.DENSITY_HIGH
                        }
                        appCtx.createConfigurationContext(cfg)
                    }.getOrElse { appCtx }

                    val wv = WebView(lowDpiCtx)
                    if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                        // 退到后台时不降级渲染进程优先级，保障静默导出不挂起
                        runCatching { wv.setRendererPriorityPolicy(WebView.RENDERER_PRIORITY_IMPORTANT, false) }
                    }
                    wv.settings.apply {
                        javaScriptEnabled = true
                        domStorageEnabled = false
                        allowFileAccess = false
                        loadsImagesAutomatically = true
                        blockNetworkImage = false
                        mixedContentMode = WebSettings.MIXED_CONTENT_COMPATIBILITY_MODE
                        cacheMode = WebSettings.LOAD_CACHE_ELSE_NETWORK
                    }
                    val density = lowDpiCtx.resources.displayMetrics.density.coerceIn(1f, 2.0f)
                    val initPhysW = (CSS_VIEW_WIDTH_PX * density).roundToInt()
                    val initPhysH = (900f * density).roundToInt()
                    wv.setBackgroundColor(android.graphics.Color.WHITE)
                    wv.layout(0, 0, initPhysW, initPhysH)
                    val session = WebViewRenderSession(wv, density, cachedImages)
                    if (cont.isActive) {
                        cont.resume(session)
                    } else {
                        session.close()
                    }
                } catch (e: Exception) {
                    if (cont.isActive) cont.resumeWithException(e)
                }
            }
        }

    private fun sniffAnyImageMime(bytes: ByteArray): String? {
        Integrity.sniffImageMime(bytes)?.let { return it }
        if (bytes.size < 16) return null
        val head = String(bytes, 0, minOf(bytes.size, 512), StandardCharsets.UTF_8).trimStart().lowercase()
        if (head.startsWith("<svg") || (head.startsWith("<?xml") && head.contains("<svg"))) {
            return "image/svg+xml"
        }
        return null
    }

    private suspend fun downloadImageToFile(url: String, targetFile: File): String? {
        val backoffsMs = longArrayOf(150L, 350L)
        val tmpFile = File(targetFile.parentFile, "${targetFile.name}.tmp")
        for (attempt in 0..2) {
            currentCoroutineContext().ensureActive()
            try {
                val req = Request.Builder()
                    .url(url)
                    .header("User-Agent", "Mozilla/5.0")
                    .get()
                    .build()
                imageHttp.newCall(req).execute().use { resp ->
                    if (!resp.isSuccessful) throw IOException("HTTP ${resp.code}")
                    val bytes = resp.body?.bytes() ?: ByteArray(0)
                    val mime = sniffAnyImageMime(bytes) ?: return null
                    FileOutputStream(tmpFile).use { fos -> fos.write(bytes) }
                    ExportCheckpointStore.promoteTempFile(tmpFile, targetFile)
                    return mime
                }
            } catch (_: Exception) {
                runCatching { tmpFile.delete() }
                if (attempt < backoffsMs.size) {
                    delay(backoffsMs[attempt])
                }
            }
        }
        return null
    }

    /**
     * 磁盘级并发图片预取：零 Base64 字符串、零 JVM 堆膨胀；支持断点缓存命中秒跳过。
     */
    private suspend fun prefetchImagesToDiskCache(
        questions: List<QuestionItem>,
        cacheDir: File,
        onProgress: (String, Float?, String?) -> Unit
    ): Map<String, CachedImage> = coroutineScope {
        val urls = Integrity.extractAllowedRemoteImageUrls(questions)
        if (urls.isEmpty()) return@coroutineScope emptyMap()

        cacheDir.mkdirs()
        val total = urls.size
        onProgress("正在轻量预取 $total 张公式与插图…", 0.28f, null)
        val completed = AtomicInteger(0)
        val cachedMap = ConcurrentHashMap<String, CachedImage>(total)
        val sem = Semaphore(4)

        urls.map { url ->
            async(Dispatchers.IO) {
                sem.withPermit {
                    currentCoroutineContext().ensureActive()
                    val keyHex = Integrity.sha256Hex(url.toByteArray(StandardCharsets.UTF_8))
                    val existing = ExportCheckpointStore.loadCachedImage(cacheDir, keyHex)
                    if (existing != null) {
                        cachedMap[url] = CachedImage(existing.first, existing.second)
                    } else {
                        val file = File(cacheDir, "$keyHex.bin")
                        val mime = downloadImageToFile(url, file)
                        if (mime != null) {
                            ExportCheckpointStore.saveCachedImageMime(cacheDir, keyHex, mime)
                            cachedMap[url] = CachedImage(file, mime)
                        } else {
                            runCatching { file.delete() }
                        }
                    }
                    val done = completed.incrementAndGet()
                    if (done == total || done % 3 == 0) {
                        onProgress("正在预取公式与插图 ($done/$total)…", 0.28f + 0.17f * done / total, null)
                    }
                }
            }
        }.awaitAll()

        cachedMap
    }

    /**
     * 双引擎流式分页制版管线（支持切片级磁盘断点续跑）：
     * - 常规题块：纯后台线程 NativePdfRenderer 矢量输出（极速、零主线程、锁屏满速）
     * - 复杂题块（<math>/<svg>/<table>/.svg）或解码异常块：自动懒启用瘦身 WebView 精准排版
     */
    private suspend fun renderQuestionsToChunkFiles(
        questions: List<QuestionItem>,
        variant: AnswerVariant,
        title: String,
        smartPagination: Boolean,
        cachedImages: Map<String, CachedImage>,
        tempDir: File,
        prefix: String,
        onChunkDone: (completedQuestions: Int, totalQuestions: Int, engineLabel: String) -> Unit
    ): List<File> {
        val fileMap = cachedImages.mapValues { it.value.file }
        val mimeMap = cachedImages.mapValues { it.value.mime }
        val nativeRenderer = NativePdfRenderer(fileMap)

        val chunks = Integrity.buildAdaptiveQuestionChunks(
            questions = questions,
            maxQuestions = 40,
            maxHtmlChars = 36_000,
            maxImages = 36
        )

        var lazyWebView: WebViewRenderSession? = null
        val outFiles = ArrayList<File>(chunks.size * 2)
        var startIdx = 1
        var prevGroup: Triple<String, String, String>? = null
        var doneQuestions = 0
        var usedNative = false
        var usedWebView = false

        suspend fun getOrCreateWebView(): WebViewRenderSession {
            lazyWebView?.let { return it }
            return createWebViewSession(cachedImages).also { lazyWebView = it }
        }

        try {
            for ((idx, rawSlice) in chunks.withIndex()) {
                currentCoroutineContext().ensureActive()
                val nativeOut = File(tempDir, "${prefix}_n_${idx}.pdf")
                val needsWebView = Integrity.requiresWebViewForPdf(rawSlice, mimeMap)

                // 断点续跑命中原生切片：0ms 跳过渲染
                if (!needsWebView && ExportCheckpointStore.hasValidChunk(nativeOut)) {
                    usedNative = true
                    outFiles.add(nativeOut)
                    val lastQ = rawSlice.last()
                    prevGroup = Triple(lastQ.subjectName, lastQ.chapterName, lastQ.questionType)
                    startIdx += rawSlice.size
                    doneQuestions += rawSlice.size
                    onChunkDone(doneQuestions, questions.size, if (usedWebView) "混合双引擎" else "原生后台矢量引擎")
                    continue
                }

                if (!needsWebView) {
                    val nativeTmp = File(tempDir, "${prefix}_n_${idx}.pdf.tmp")
                    try {
                        val engineTag = if (usedWebView) "混合双引擎" else "原生后台矢量引擎"
                        val nextGroup = withContext(nativeBgDispatcher) {
                            nativeRenderer.renderChunkToFile(
                                questions = rawSlice,
                                variant = variant,
                                title = title,
                                startIndex = startIdx,
                                includeHeader = (idx == 0),
                                initialGroup = prevGroup,
                                smartPagination = smartPagination,
                                outFile = nativeTmp
                            )
                        }
                        ExportCheckpointStore.promoteTempFile(nativeTmp, nativeOut)
                        usedNative = true
                        outFiles.add(nativeOut)
                        prevGroup = nextGroup
                        startIdx += rawSlice.size
                        doneQuestions += rawSlice.size
                        onChunkDone(doneQuestions, questions.size, engineTag)
                        continue
                    } catch (_: NativeFallbackNeededException) {
                        runCatching { nativeTmp.delete() }
                        runCatching { nativeOut.delete() }
                    }
                }

                // 复杂 HTML / 公式 / 表格 或 原生降级切片：按更小粒度逐片生成并立即写盘释放
                usedWebView = true
                val subSlices = if (rawSlice.size > 20) {
                    Integrity.buildAdaptiveQuestionChunks(rawSlice, maxQuestions = 20, maxHtmlChars = 22_000, maxImages = 24)
                } else {
                    listOf(rawSlice)
                }
                val engineTag = if (usedNative) "混合双引擎 (自动降级)" else "低负载兼容引擎"

                for ((subIdx, sub) in subSlices.withIndex()) {
                    currentCoroutineContext().ensureActive()
                    val subOut = File(tempDir, "${prefix}_w_${idx}_${subIdx}.pdf")
                    if (ExportCheckpointStore.hasValidChunk(subOut)) {
                        outFiles.add(subOut)
                        val lastQ = sub.last()
                        prevGroup = Triple(lastQ.subjectName, lastQ.chapterName, lastQ.questionType)
                        startIdx += sub.size
                        doneQuestions += sub.size
                        onChunkDone(doneQuestions, questions.size, engineTag)
                        continue
                    }
                    val session = getOrCreateWebView()
                    val html = withContext(Dispatchers.Default) {
                        Integrity.buildExportDocumentHtml(
                            questions = sub,
                            variant = variant,
                            title = title,
                            startIndex = startIdx,
                            includeHeader = (idx == 0 && subIdx == 0),
                            initialGroup = prevGroup,
                            smartPagination = smartPagination
                        )
                    }
                    val subTmp = File(tempDir, "${prefix}_w_${idx}_${subIdx}.pdf.tmp")
                    val doc = session.renderHtmlToPdfDocument(html)
                    withContext(Dispatchers.IO) {
                        try {
                            FileOutputStream(subTmp).use { fos -> doc.writeTo(fos) }
                            ExportCheckpointStore.promoteTempFile(subTmp, subOut)
                        } finally {
                            doc.close()
                        }
                    }
                    outFiles.add(subOut)
                    val lastQ = sub.last()
                    prevGroup = Triple(lastQ.subjectName, lastQ.chapterName, lastQ.questionType)
                    startIdx += sub.size
                    doneQuestions += sub.size
                    onChunkDone(doneQuestions, questions.size, engineTag)
                }
            }
            return outFiles
        } finally {
            lazyWebView?.close()
        }
    }

    private suspend fun mergeChunkFilesToTarget(chunkFiles: List<File>, targetPdf: File) = withContext(Dispatchers.IO) {
        val tmpTarget = File(targetPdf.parentFile, "${targetPdf.name}.tmp")
        if (chunkFiles.size == 1) {
            chunkFiles.first().copyTo(tmpTarget, overwrite = true)
            ExportCheckpointStore.promoteTempFile(tmpTarget, targetPdf)
            return@withContext
        }
        PDFBoxResourceLoader.init(context.applicationContext)
        val merger = PDFMergerUtility()
        merger.destinationFileName = tmpTarget.absolutePath
        chunkFiles.forEach { merger.addSource(it) }
        merger.mergeDocuments(MemoryUsageSetting.setupTempFileOnly())
        ExportCheckpointStore.promoteTempFile(tmpTarget, targetPdf)
    }

    private fun streamFileToZipAndSha256(sourceFile: File, zos: ZipOutputStream): String {
        val digest = MessageDigest.getInstance("SHA-256")
        val buf = ByteArray(64 * 1024)
        DigestInputStream(FileInputStream(sourceFile), digest).use { dis ->
            while (true) {
                val n = dis.read(buf)
                if (n <= 0) break
                zos.write(buf, 0, n)
            }
        }
        return digest.digest().joinToString("") { "%02x".format(it) }
    }

    suspend fun exportMergedPdf(
        questions: List<QuestionItem>,
        variant: AnswerVariant,
        baseName: String,
        smartPagination: Boolean = true,
        onProgress: (String, Float?) -> Unit
    ): ExportedFileEntry = exportMergedPdfWithEngine(questions, variant, baseName, smartPagination) { msg, frac, _ ->
        onProgress(msg, frac)
    }

    suspend fun exportMergedPdfWithEngine(
        questions: List<QuestionItem>,
        variant: AnswerVariant,
        baseName: String,
        smartPagination: Boolean = true,
        checkpointFilesDir: File? = null,
        onProgress: (String, Float?, String?) -> Unit
    ): ExportedFileEntry = withContext(Dispatchers.Default) {
        Integrity.validateQuestions(questions)
        onProgress("正在准备 ${questions.size} 道题（后台双引擎）…", 0.28f, null)

        val jobDir = checkpointFilesDir?.let { ExportCheckpointStore.activeJobDir(it).apply { mkdirs() } }
        val tempDir = if (jobDir != null) {
            ExportCheckpointStore.chunksDir(jobDir).apply { mkdirs() }
        } else {
            File(context.cacheDir, "pdf_chunks_${System.nanoTime()}").apply { mkdirs() }
        }
        val imgCacheDir = if (jobDir != null) {
            ExportCheckpointStore.imgCacheDir(jobDir).apply { mkdirs() }
        } else {
            File(tempDir, "img_cache")
        }

        val vTag = when (variant) {
            AnswerVariant.WITH_ANSWERS_RED -> "红标答案"
            AnswerVariant.WITH_ANSWERS_PLAIN -> "普通答案"
            AnswerVariant.WITHOUT_ANSWERS -> "无答案"
        }
        val ts = SimpleDateFormat("yyyyMMdd_HHmmss", Locale.CHINA).format(Date())
        val fileName = "${Integrity.safeArchiveSegment(baseName)}_${vTag}_$ts.pdf"
        val dir = withContext(Dispatchers.IO) { File(context.filesDir, "exports").apply { mkdirs() } }
        val localFile = File(dir, fileName)

        try {
            val existingMeta = checkpointFilesDir?.let { ExportCheckpointStore.loadMeta(it) }
            val cachedImages = prefetchImagesToDiskCache(questions, imgCacheDir, onProgress)
            val totalQ = questions.size.coerceAtLeast(1)
            val chunkFiles = renderQuestionsToChunkFiles(
                questions = questions,
                variant = variant,
                title = baseName,
                smartPagination = smartPagination,
                cachedImages = cachedImages,
                tempDir = tempDir,
                prefix = "chunk"
            ) { doneQ, _, engine ->
                val frac = 0.46f + 0.46f * doneQ / totalQ
                if (checkpointFilesDir != null && existingMeta != null) {
                    ExportCheckpointStore.saveMeta(
                        checkpointFilesDir,
                        existingMeta.copy(completedQuestions = doneQ, stage = "rendering", updatedAtMs = System.currentTimeMillis())
                    )
                }
                onProgress("[$engine] 已制版 $doneQ/$totalQ 题…", frac, engine)
            }
            onProgress("正在合成最终 A4 PDF 文档…", 0.94f, null)
            mergeChunkFilesToTarget(chunkFiles, localFile)

            // 合并成功后立即自动释放分片、图片缓存与 HTTP 连接池
            withContext(NonCancellable + Dispatchers.IO) {
                if (checkpointFilesDir != null) {
                    ExportCheckpointStore.clearActiveCheckpoint(checkpointFilesDir)
                } else {
                    tempDir.deleteRecursively()
                }
                evictIdleConnections()
            }
        } catch (e: Throwable) {
            if (checkpointFilesDir == null) {
                withContext(NonCancellable + Dispatchers.IO) { tempDir.deleteRecursively() }
            }
            evictIdleConnections()
            throw e
        }

        onProgress("正在写入系统 Download/CCTRExport 目录…", 0.98f, null)
        withContext(Dispatchers.IO) {
            mirrorToDownloads(fileName, "application/pdf", localFile)
        }
        ExportedFileEntry(
            name = fileName,
            path = localFile.absolutePath,
            sizeBytes = localFile.length(),
            createdAt = ts,
            questionCount = questions.size,
            format = ExportFormat.MERGED_PDF
        )
    }

    suspend fun exportCategorizedZip(
        questions: List<QuestionItem>,
        variant: AnswerVariant,
        baseName: String,
        smartPagination: Boolean = true,
        onProgress: (String, Float?) -> Unit
    ): ExportedFileEntry = exportCategorizedZipWithEngine(questions, variant, baseName, smartPagination) { msg, frac, _ ->
        onProgress(msg, frac)
    }

    suspend fun exportCategorizedZipWithEngine(
        questions: List<QuestionItem>,
        variant: AnswerVariant,
        baseName: String,
        smartPagination: Boolean = true,
        checkpointFilesDir: File? = null,
        onProgress: (String, Float?, String?) -> Unit
    ): ExportedFileEntry = withContext(Dispatchers.Default) {
        Integrity.validateQuestions(questions)
        onProgress("正在准备分类归档 ${questions.size} 道题…", 0.28f, null)

        val jobDir = checkpointFilesDir?.let { ExportCheckpointStore.activeJobDir(it).apply { mkdirs() } }
        val tempDir = if (jobDir != null) {
            ExportCheckpointStore.chunksDir(jobDir).apply { mkdirs() }
        } else {
            File(context.cacheDir, "zip_chunks_${System.nanoTime()}").apply { mkdirs() }
        }
        val groupsDir = if (jobDir != null) {
            ExportCheckpointStore.groupsDir(jobDir).apply { mkdirs() }
        } else {
            File(tempDir, "groups").apply { mkdirs() }
        }
        val imgCacheDir = if (jobDir != null) {
            ExportCheckpointStore.imgCacheDir(jobDir).apply { mkdirs() }
        } else {
            File(tempDir, "img_cache")
        }

        val groups = questions.groupBy { Triple(it.subjectName, it.chapterName, it.questionType) }
        val usedPaths = HashSet<String>()
        val groupEntries = groups.entries.toList()
        val relPaths = ArrayList<String>(groupEntries.size)
        for ((key, _) in groupEntries) {
            val sDir = Integrity.safeArchiveSegment(key.first)
            val cDir = Integrity.safeArchiveSegment(key.second)
            val tName = Integrity.safeArchiveSegment(key.third)
            var relPath = "$sDir/$cDir/$tName.pdf"
            var suffix = 2
            while (!usedPaths.add(relPath.lowercase())) {
                relPath = "$sDir/$cDir/${tName}_$suffix.pdf"
                suffix++
            }
            relPaths.add(relPath)
        }

        val vTag = when (variant) {
            AnswerVariant.WITH_ANSWERS_RED -> "红标答案"
            AnswerVariant.WITH_ANSWERS_PLAIN -> "普通答案"
            AnswerVariant.WITHOUT_ANSWERS -> "无答案"
        }
        val ts = SimpleDateFormat("yyyyMMdd_HHmmss", Locale.CHINA).format(Date())
        val fileName = "${Integrity.safeArchiveSegment(baseName)}_${vTag}_$ts.zip"
        val dir = withContext(Dispatchers.IO) { File(context.filesDir, "exports").apply { mkdirs() } }
        val localZip = File(dir, fileName)
        val tmpZip = File(dir, "${fileName}.tmp")
        val manifestGroups = JSONArray()

        try {
            val existingMeta = checkpointFilesDir?.let { ExportCheckpointStore.loadMeta(it) }
            val cachedImages = prefetchImagesToDiskCache(questions, imgCacheDir, onProgress)
            val totalQ = questions.size.coerceAtLeast(1)
            var doneQuestions = 0

            // 第 1 阶段：逐组渲染并落盘合并分组 PDF（每组完成后即可断点复用并释放零碎 chunk）
            val preparedGroupPdfs = ArrayList<File>(groupEntries.size)
            for (gIdx in groupEntries.indices) {
                currentCoroutineContext().ensureActive()
                val (key, items) = groupEntries[gIdx]
                val groupTitle = "${key.first} / ${key.second} / ${key.third}"
                val groupPdf = File(groupsDir, "grp_${gIdx}.pdf")
                val cachedSha = ExportCheckpointStore.loadGroupSha(groupsDir, gIdx)

                if (cachedSha != null && ExportCheckpointStore.hasValidChunk(groupPdf)) {
                    doneQuestions += items.size
                    val frac = 0.46f + 0.40f * doneQuestions / totalQ
                    onProgress("[断点恢复] 复用分组 (${gIdx + 1}/${groupEntries.size})：${key.second} / ${key.third}", frac, "断点续跑")
                    preparedGroupPdfs.add(groupPdf)
                    continue
                }

                val baseDone = doneQuestions
                val chunkFiles = renderQuestionsToChunkFiles(
                    questions = items,
                    variant = variant,
                    title = groupTitle,
                    smartPagination = smartPagination,
                    cachedImages = cachedImages,
                    tempDir = tempDir,
                    prefix = "grp_$gIdx"
                ) { qInGroup, _, engine ->
                    val frac = 0.46f + 0.40f * (baseDone + qInGroup) / totalQ
                    onProgress("[$engine] 分类 (${gIdx + 1}/${groupEntries.size})：${key.second} / ${key.third}", frac, engine)
                }
                doneQuestions += items.size

                mergeChunkFilesToTarget(chunkFiles, groupPdf)
                chunkFiles.forEach { runCatching { it.delete() } }

                val digest = MessageDigest.getInstance("SHA-256")
                val buf = ByteArray(64 * 1024)
                FileInputStream(groupPdf).use { fis ->
                    while (true) {
                        val n = fis.read(buf)
                        if (n <= 0) break
                        digest.update(buf, 0, n)
                    }
                }
                val sha = digest.digest().joinToString("") { "%02x".format(it) }
                ExportCheckpointStore.saveGroupSha(groupsDir, gIdx, sha)
                if (checkpointFilesDir != null && existingMeta != null) {
                    ExportCheckpointStore.saveMeta(
                        checkpointFilesDir,
                        existingMeta.copy(completedQuestions = doneQuestions, stage = "grouping", updatedAtMs = System.currentTimeMillis())
                    )
                }
                preparedGroupPdfs.add(groupPdf)
            }

            // 第 2 阶段：流式写入 ZIP 归档（零整包堆占用）
            onProgress("正在流式打包 ZIP 归档并校验 SHA-256…", 0.90f, null)
            withContext(Dispatchers.IO) {
                ZipOutputStream(FileOutputStream(tmpZip)).use { zos ->
                    zos.setLevel(Deflater.BEST_SPEED)
                    for (gIdx in groupEntries.indices) {
                        currentCoroutineContext().ensureActive()
                        val (key, items) = groupEntries[gIdx]
                        val relPath = relPaths[gIdx]
                        val groupPdf = preparedGroupPdfs[gIdx]
                        zos.putNextEntry(ZipEntry(relPath))
                        val shaHex = streamFileToZipAndSha256(groupPdf, zos)
                        zos.closeEntry()
                        manifestGroups.put(
                            JSONObject().apply {
                                put("subject", key.first)
                                put("chapter", key.second)
                                put("type", key.third)
                                put("path", relPath)
                                put("count", items.size)
                                put("questionIds", JSONArray(items.map { it.id }))
                                put("sha256", shaHex)
                            }
                        )
                    }

                    val manifest = JSONObject().apply {
                        put("version", 1)
                        put("variant", variant.key)
                        put("questionCount", questions.size)
                        put("groups", manifestGroups)
                    }
                    zos.putNextEntry(ZipEntry("导出清单.json"))
                    zos.write(manifest.toString(2).toByteArray(Charsets.UTF_8))
                    zos.closeEntry()
                }
                ExportCheckpointStore.promoteTempFile(tmpZip, localZip)
            }

            // 全部打包完成后立即清除断点与缓存、释放连接池
            withContext(NonCancellable + Dispatchers.IO) {
                if (checkpointFilesDir != null) {
                    ExportCheckpointStore.clearActiveCheckpoint(checkpointFilesDir)
                } else {
                    tempDir.deleteRecursively()
                }
                evictIdleConnections()
            }
        } catch (e: Throwable) {
            runCatching { tmpZip.delete() }
            if (checkpointFilesDir == null) {
                withContext(NonCancellable + Dispatchers.IO) { tempDir.deleteRecursively() }
            }
            evictIdleConnections()
            throw e
        }

        onProgress("正在写入系统 Download/CCTRExport 目录…", 0.98f, null)
        withContext(Dispatchers.IO) {
            mirrorToDownloads(fileName, "application/zip", localZip)
        }
        ExportedFileEntry(
            name = fileName,
            path = localZip.absolutePath,
            sizeBytes = localZip.length(),
            createdAt = ts,
            questionCount = questions.size,
            format = ExportFormat.CATEGORIZED_ZIP
        )
    }

    suspend fun exportFormattedFile(
        questions: List<QuestionItem>,
        format: ExportFormat,
        variant: AnswerVariant,
        baseName: String,
        onProgress: (String, Float?) -> Unit
    ): ExportedFileEntry = withContext(Dispatchers.IO) {
        Integrity.validateQuestions(questions)
        onProgress("正在转换 ${questions.size} 道题为 ${format.label}…", 0.55f)
        val bytes = when (format) {
            ExportFormat.EXCEL_XLSX -> FormatConverter.exportToXlsx(questions, variant, baseName)
            ExportFormat.ANKI_TSV -> FormatConverter.exportToAnkiTsv(questions, baseName)
            ExportFormat.MARKDOWN_MD -> FormatConverter.exportToMarkdown(questions, variant, baseName)
            ExportFormat.STANDARD_JSON -> FormatConverter.exportToJson(questions, variant, baseName)
            else -> error("不支持的快捷格式：$format")
        }
        val vTag = when (variant) {
            AnswerVariant.WITH_ANSWERS_RED -> "红标答案"
            AnswerVariant.WITH_ANSWERS_PLAIN -> "普通答案"
            AnswerVariant.WITHOUT_ANSWERS -> "无答案"
        }
        val ts = SimpleDateFormat("yyyyMMdd_HHmmss", Locale.CHINA).format(Date())
        val fileName = "${Integrity.safeArchiveSegment(baseName)}_${vTag}_$ts.${format.ext}"
        val dir = File(context.filesDir, "exports").apply { mkdirs() }
        val localFile = File(dir, fileName)
        localFile.writeBytes(bytes)
        onProgress("正在写入系统 Download/CCTRExport 目录…", 0.92f)
        mirrorToDownloads(fileName, format.mimeType, localFile)
        ExportedFileEntry(
            name = fileName,
            path = localFile.absolutePath,
            sizeBytes = localFile.length(),
            createdAt = ts,
            questionCount = questions.size,
            format = format
        )
    }

    private fun mirrorToDownloads(fileName: String, mimeType: String, sourceFile: File) {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            runCatching {
                val values = ContentValues().apply {
                    put(MediaStore.Downloads.DISPLAY_NAME, fileName)
                    put(MediaStore.Downloads.MIME_TYPE, mimeType)
                    put(MediaStore.Downloads.RELATIVE_PATH, Environment.DIRECTORY_DOWNLOADS + "/CCTRExport")
                }
                val uri = context.contentResolver.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, values)
                if (uri != null) {
                    context.contentResolver.openOutputStream(uri)?.use { out ->
                        sourceFile.inputStream().use { inp -> inp.copyTo(out) }
                    }
                }
            }
        }
    }

    fun listSavedExports(): List<File> {
        val dir = File(context.filesDir, "exports")
        if (!dir.exists()) return emptyList()
        return dir.listFiles()?.sortedByDescending { it.lastModified() } ?: emptyList()
    }

    fun extractPdfText(pdfBytes: ByteArray): String {
        return runCatching {
            PDFBoxResourceLoader.init(context.applicationContext)
            PDDocument.load(ByteArrayInputStream(pdfBytes)).use { doc ->
                PDFTextStripper().getText(doc).orEmpty()
            }
        }.getOrDefault("")
    }

    suspend fun exportCustomHtmlToPdf(
        html: String,
        baseName: String,
        questionCount: Int,
        onProgress: (String, Float?) -> Unit
    ): ExportedFileEntry = withContext(Dispatchers.Default) {
        val ts = SimpleDateFormat("yyyyMMdd_HHmmss", Locale.CHINA).format(Date())
        val fileName = "${Integrity.safeArchiveSegment(baseName)}_考点融合讲义_$ts.pdf"
        val dir = withContext(Dispatchers.IO) { File(context.filesDir, "exports").apply { mkdirs() } }
        val localFile = File(dir, fileName)

        onProgress("正在启动轻量 A4 排版引擎渲染融合讲义…", 0.35f)
        val session = createWebViewSession(emptyMap())
        try {
            val doc = session.renderHtmlToPdfDocument(html)
            onProgress("正在写入融合 A4 PDF…", 0.90f)
            withContext(Dispatchers.IO) {
                try {
                    FileOutputStream(localFile).use { fos -> doc.writeTo(fos) }
                } finally {
                    doc.close()
                }
            }
        } finally {
            session.close()
        }
        withContext(Dispatchers.IO) {
            mirrorToDownloads(fileName, "application/pdf", localFile)
        }
        ExportedFileEntry(
            name = fileName,
            path = localFile.absolutePath,
            sizeBytes = localFile.length(),
            createdAt = ts,
            questionCount = questionCount,
            format = ExportFormat.MERGED_PDF
        )
    }

    suspend fun saveRawExportBytes(
        bytes: ByteArray,
        baseName: String,
        suffixLabel: String,
        ext: String,
        mimeType: String,
        questionCount: Int
    ): File = withContext(Dispatchers.IO) {
        val ts = SimpleDateFormat("yyyyMMdd_HHmmss", Locale.CHINA).format(Date())
        val fileName = "${Integrity.safeArchiveSegment(baseName)}_${suffixLabel}_$ts.$ext"
        val dir = File(context.filesDir, "exports").apply { mkdirs() }
        val localFile = File(dir, fileName)
        localFile.writeBytes(bytes)
        mirrorToDownloads(fileName, mimeType, localFile)
        localFile
    }
}
