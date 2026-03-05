import Foundation
import Vision
import AppKit
import CoreGraphics
import ImageIO

// MARK: - Find My Window Capture + OCR
// Captures the Find My app window via screencapture CLI and performs OCR using Vision framework.
// Outputs JSON array of recognized text with bounding boxes.
// Uses screencapture instead of deprecated CGWindowListCreateImage (removed in macOS 15+).

struct OCRResult: Codable {
    let text: String
    let x: Double
    let y: Double
    let width: Double
    let height: Double
    let confidence: Float
}

// MARK: - Window Info

struct WindowInfo {
    let windowID: Int
    let x: Int
    let y: Int
    let width: Int
    let height: Int
}

func findWindowInfo(for processName: String) -> WindowInfo? {
    // Use AppleScript to get window position and size (more reliable on Tahoe)
    let script = """
    tell application "System Events"
        tell process "\(processName)"
            set winPos to position of window 1
            set winSize to size of window 1
            return (item 1 of winPos as text) & "," & (item 2 of winPos as text) & "," & (item 1 of winSize as text) & "," & (item 2 of winSize as text)
        end tell
    end tell
    """

    var error: NSDictionary?
    guard let appleScript = NSAppleScript(source: script) else { return nil }
    let result = appleScript.executeAndReturnError(&error)
    if error != nil { return nil }

    let parts = result.stringValue?.split(separator: ",").compactMap { Int($0.trimmingCharacters(in: .whitespaces)) }
    guard let p = parts, p.count == 4 else { return nil }

    return WindowInfo(windowID: 0, x: p[0], y: p[1], width: p[2], height: p[3])
}

// MARK: - Screenshot via screencapture CLI

func captureScreenToFile(_ path: String) -> Bool {
    let process = Process()
    process.executableURL = URL(fileURLWithPath: "/usr/sbin/screencapture")
    process.arguments = ["-x", path]  // -x = no sound

    do {
        try process.run()
        process.waitUntilExit()
        return process.terminationStatus == 0
    } catch {
        return false
    }
}

func captureRegionToFile(_ path: String, x: Int, y: Int, width: Int, height: Int) -> Bool {
    let process = Process()
    process.executableURL = URL(fileURLWithPath: "/usr/sbin/screencapture")
    process.arguments = ["-x", "-R", "\(x),\(y),\(width),\(height)", path]

    do {
        try process.run()
        process.waitUntilExit()
        return process.terminationStatus == 0
    } catch {
        return false
    }
}

func loadImage(from path: String) -> CGImage? {
    let url = URL(fileURLWithPath: path)
    guard let imageSource = CGImageSourceCreateWithURL(url as CFURL, nil) else { return nil }
    return CGImageSourceCreateImageAtIndex(imageSource, 0, nil)
}

func captureWindow(processName: String) -> CGImage? {
    guard let info = findWindowInfo(for: processName) else {
        fputs("ERROR: Could not get window info for \(processName)\n", stderr)
        return nil
    }

    fputs("DEBUG: Window at \(info.x),\(info.y) size \(info.width)x\(info.height)\n", stderr)

    let tmpPath = NSTemporaryDirectory() + "findmy_capture_\(ProcessInfo.processInfo.processIdentifier).png"

    guard captureRegionToFile(tmpPath, x: info.x, y: info.y, width: info.width, height: info.height) else {
        fputs("ERROR: screencapture failed\n", stderr)
        return nil
    }

    // Check file exists and has content
    let fm = FileManager.default
    if fm.fileExists(atPath: tmpPath) {
        if let attrs = try? fm.attributesOfItem(atPath: tmpPath),
           let size = attrs[.size] as? Int {
            fputs("DEBUG: Screenshot file size: \(size) bytes\n", stderr)
        }
    } else {
        fputs("ERROR: Screenshot file not found at \(tmpPath)\n", stderr)
        return nil
    }

    let image = loadImage(from: tmpPath)
    if let img = image {
        fputs("DEBUG: Loaded image \(img.width)x\(img.height)\n", stderr)
    } else {
        fputs("ERROR: Failed to load image from \(tmpPath)\n", stderr)
    }

    // Clean up
    try? fm.removeItem(atPath: tmpPath)

    return image
}

func captureFullScreen() -> CGImage? {
    let tmpPath = NSTemporaryDirectory() + "findmy_fullscreen_\(ProcessInfo.processInfo.processIdentifier).png"
    defer { try? FileManager.default.removeItem(atPath: tmpPath) }

    guard captureScreenToFile(tmpPath) else { return nil }
    return loadImage(from: tmpPath)
}

// MARK: - OCR

func performOCR(on image: CGImage) -> [OCRResult] {
    let request = VNRecognizeTextRequest()
    request.recognitionLevel = .accurate
    request.recognitionLanguages = ["en", "de", "hr"]
    request.usesLanguageCorrection = true

    let handler = VNImageRequestHandler(cgImage: image)
    do {
        try handler.perform([request])
    } catch {
        fputs("ERROR: OCR failed: \(error)\n", stderr)
        return []
    }

    guard let observations = request.results else {
        fputs("ERROR: No OCR results\n", stderr)
        return []
    }

    fputs("DEBUG: OCR found \(observations.count) text blocks\n", stderr)

    var results: [OCRResult] = []
    for observation in observations {
        guard let candidate = observation.topCandidates(1).first else { continue }

        let boundingBox = observation.boundingBox
        results.append(OCRResult(
            text: candidate.string,
            x: Double(boundingBox.origin.x),
            y: Double(1.0 - boundingBox.origin.y - boundingBox.height),
            width: Double(boundingBox.width),
            height: Double(boundingBox.height),
            confidence: candidate.confidence
        ))
    }

    // Sort by y position (top to bottom)
    results.sort { $0.y < $1.y }

    return results
}

// MARK: - Click Items Tab via AppleScript

func clickItemsTab() -> Bool {
    let script = """
    tell application "System Events"
        tell process "FindMy"
            set frontmost to true
            delay 0.5
            -- Find and click the Items radio button
            try
                set tabGroups to every tab group of every group of every group of every group of every group of every group of every group of every group of every group of every group of every group of every group of every group of window 1
                repeat with tg in tabGroups
                    repeat with innerTg in tg
                        try
                            set rbs to every radio button of innerTg
                            repeat with rb in rbs
                                if title of rb is "Items" then
                                    click rb
                                    return true
                                end if
                            end repeat
                        end try
                    end repeat
                end repeat
            end try
            return false
        end tell
    end tell
    """

    var error: NSDictionary?
    if let appleScript = NSAppleScript(source: script) {
        let result = appleScript.executeAndReturnError(&error)
        if error == nil {
            return result.booleanValue
        }
    }
    return false
}

func activateFindMy() -> Bool {
    let script = """
    tell application "FindMy" to activate
    delay 2
    """
    var error: NSDictionary?
    if let appleScript = NSAppleScript(source: script) {
        appleScript.executeAndReturnError(&error)
        return error == nil
    }
    return false
}

// MARK: - Main

func printUsage() {
    let usage = """
    Usage: findmy-capture [command]

    Commands:
      capture     Capture Find My window and perform OCR (default)
      screenshot  Save screenshot to file (for debugging)
      activate    Open and activate Find My app
      items       Click the Items tab
      full        Full pipeline: activate → items tab → capture → OCR

    Output (capture/full): JSON array of OCR results with bounding boxes
    """
    fputs(usage, stderr)
}

func outputJSON(_ results: [OCRResult]) {
    let encoder = JSONEncoder()
    encoder.outputFormatting = [.prettyPrinted, .sortedKeys]
    if let data = try? encoder.encode(results),
       let json = String(data: data, encoding: .utf8) {
        print(json)
    }
}

let args = CommandLine.arguments
let command = args.count > 1 ? args[1] : "capture"

switch command {
case "activate":
    if activateFindMy() {
        fputs("Find My activated\n", stderr)
    } else {
        fputs("ERROR: Could not activate Find My\n", stderr)
        exit(1)
    }

case "items":
    if clickItemsTab() {
        fputs("Items tab clicked\n", stderr)
    } else {
        fputs("WARNING: Could not click Items tab (may already be active)\n", stderr)
    }

case "screenshot":
    let outputPath = args.count > 2 ? args[2] : "/tmp/findmy_capture.png"
    guard let info = findWindowInfo(for: "FindMy") else {
        fputs("ERROR: Find My window not found. Is the app running?\n", stderr)
        exit(1)
    }
    guard captureRegionToFile(outputPath, x: info.x, y: info.y, width: info.width, height: info.height) else {
        fputs("ERROR: Could not capture window\n", stderr)
        exit(1)
    }
    fputs("Screenshot saved to \(outputPath)\n", stderr)

case "capture":
    guard let image = captureWindow(processName: "FindMy") else {
        fputs("ERROR: Find My window not found. Is the app running?\n", stderr)
        exit(1)
    }
    let results = performOCR(on: image)
    outputJSON(results)

case "full":
    // Full pipeline
    fputs("Activating Find My...\n", stderr)
    _ = activateFindMy()

    fputs("Clicking Items tab...\n", stderr)
    _ = clickItemsTab()

    fputs("Waiting for UI to settle...\n", stderr)
    Thread.sleep(forTimeInterval: 2.0)

    guard let image = captureWindow(processName: "FindMy") else {
        fputs("ERROR: Find My window not found\n", stderr)
        exit(1)
    }

    let results = performOCR(on: image)
    outputJSON(results)

case "help", "--help", "-h":
    printUsage()

default:
    fputs("Unknown command: \(command)\n", stderr)
    printUsage()
    exit(1)
}
