import { useEffect, useRef, useState } from 'react'

type Props = {
    folder: string
    frameCount: number
    progress: number
    ext?: string
    reverse?: boolean
    nextFolder?: string | null
    nextFrameCount?: number
}

const pad = (n: number) => String(n).padStart(4, '0')
const folderCache = new Map<string, HTMLImageElement[]>()

function preloadFolder(
    folder: string,
    frameCount: number,
    ext: string,
    onProgress?: (loaded: number) => void
): () => void {
    if (!folder || frameCount <= 0) {
        onProgress?.(0)
        return () => {}
    }

    const cacheKey = `${folder}:${frameCount}:${ext}`
    const cached = folderCache.get(cacheKey)
    if (cached && cached.length === frameCount) {
        onProgress?.(frameCount)
        return () => {}
    }

    let count = 0
    let cancelled = false
    const images: HTMLImageElement[] = []

    for (let i = 1; i <= frameCount; i++) {
        const img = new Image()
        img.onload = img.onerror = () => {
            if (!cancelled) {
                count++
                onProgress?.(count)
            }
        }
        img.src = `${folder}/f_${pad(i)}.${ext}`
        images.push(img)
    }

    folderCache.set(cacheKey, images)

    return () => {
        cancelled = true
    }
}

export default function FramePlayer({
    folder,
    frameCount,
    progress,
    ext = 'webp',
    reverse = false,
    nextFolder = null,
    nextFrameCount = 0,
}: Props) {
    const canvasRef = useRef<HTMLCanvasElement>(null)
    const [loaded, setLoaded] = useState(0)

    // Preload current folder (and next folder in background)
    useEffect(() => {
        setLoaded(0)
        const cancelCurrent = preloadFolder(folder, frameCount, ext, setLoaded)
        const cancelNext =
            nextFolder && nextFrameCount > 0
                ? preloadFolder(nextFolder, nextFrameCount, ext)
                : () => {}

        return () => {
            cancelCurrent()
            cancelNext()
        }
    }, [folder, frameCount, ext, nextFolder, nextFrameCount])

    // Resize canvas only when container size changes
    useEffect(() => {
        const canvas = canvasRef.current
        if (!canvas) return

        const updateSize = () => {
            const rect = canvas.getBoundingClientRect()
            if (!rect.width || !rect.height) return

            const dpr = window.devicePixelRatio || 1
            const targetW = Math.round(rect.width * dpr)
            const targetH = Math.round(rect.height * dpr)

            if (canvas.width !== targetW || canvas.height !== targetH) {
                canvas.width = targetW
                canvas.height = targetH
            }
        }

        updateSize()
        const observer = new ResizeObserver(updateSize)
        observer.observe(canvas)

        return () => observer.disconnect()
    }, [])

    // Draw the selected frame
    useEffect(() => {
        const canvas = canvasRef.current
        if (!canvas || !canvas.width || !canvas.height || frameCount <= 0) return

        const ctx = canvas.getContext('2d')
        if (!ctx) return

        const effectiveProgress = reverse ? 1 - progress : progress
        const index = Math.min(
            frameCount - 1,
            Math.max(0, Math.round(effectiveProgress * (frameCount - 1)))
        )

        const cacheKey = `${folder}:${frameCount}:${ext}`
        const images = folderCache.get(cacheKey)
        const img = images?.[index]
        if (!img || !img.complete || !img.naturalWidth) return

        ctx.clearRect(0, 0, canvas.width, canvas.height)

        // Cover fit: fill the canvas without stretching
        const scale = Math.max(
            canvas.width / img.naturalWidth,
            canvas.height / img.naturalHeight
        )

        const width = img.naturalWidth * scale
        const height = img.naturalHeight * scale

        ctx.drawImage(
            img,
            (canvas.width - width) / 2,
            (canvas.height - height) / 2,
            width,
            height
        )
    }, [folder, ext, progress, loaded, frameCount, reverse])

    const ready = frameCount <= 0 || loaded >= frameCount
    const percentage = frameCount
        ? Math.min(100, Math.round((loaded / frameCount) * 100))
        : 100

    return (
        <div className="relative w-full h-full overflow-hidden rounded-xl bg-[#080d13]">
            <canvas
                ref={canvasRef}
                className="block w-full h-full"
            />

            {!ready && (
                <div className="absolute inset-0 flex flex-col items-center justify-center bg-[#0a0e14]/90">
                    <div className="h-1 w-48 overflow-hidden rounded-full bg-white/10 mb-4">
                        <div
                            className="h-full bg-cyan-400 transition-all duration-200"
                            style={{ width: `${percentage}%` }}
                        />
                    </div>

                    <span className="font-mono text-sm text-cyan-300">
                        LOADING SATELLITE FEED {percentage}%
                    </span>

                    <span className="mt-2 text-xs text-gray-500">
                        Preparing {loaded} / {frameCount} frames
                    </span>
                </div>
            )}
        </div>
    )
}
