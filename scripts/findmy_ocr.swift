#!/usr/bin/env swift
// AirTag Tracker: Find My Window Capture + Vision OCR
// Called via: swift Scripts/findmy_ocr.swift [capture|screenshot|full]
// Output: JSON array of OCR text blocks with bounding boxes

import Foundation
import Vision
import AppKit
import ImageIO

// MARK: - Data Types

struct OCRResult: Codable {
    let text: String
    let x: Double
    let y: Double
    let width: Double
    let height: Double
    let confidence: Float
}

// MARK: - Window Info

func getWindowRect(processName: String) -> (x: Int, y: Int, w: Int, h: Int)? {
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
    guard let as_ = NSAppleScript(source: script) else { return nil }
    let result = as_.executeAndReturnError(&error)
    if error != nil { return nil }
    let parts = result.stringValue?.split(separator: ",").compactMap { Int($0.trimmingCharacters(in: .whitespaces)) }
    guard let p = parts, p.count == 4 else { return nil }
    return (p[0], p[1], p[2], p[3])
}

// MARK: - Screenshot

func captureRegion(x: Int, y: Int, w: Int, h: Int, to path: String) -> Bool {
    let proc = Process()
    proc.executableURL = URL(fileURLWithPath: "/usr/sbin/screencapture")
    proc.arguments = ["-x", "-R", "\(x),\(y),\(w),\(h)", path]
    do {
        try proc.run()
        proc.waitUntilExit()
        return proc.terminationStatus == 0
    } catch { return false }
}

func captureFullScreen(to path: String) -> Bool {
    let proc = Process()
    proc.executableURL = URL(fileURLWithPath: "/usr/sbin/screencapture")
    proc.arguments = ["-x", path]
    do {
        try proc.run()
        proc.waitUntilExit()
        return proc.terminationStatus == 0
    } catch { return false }
}

// MARK: - Image Loading

func loadImage(from path: String) -> CGImage? {
    let url = URL(fileURLWithPath: path)
    guard let src = CGImageSourceCreateWithURL(url as CFURL, nil) else { return nil }
    return CGImageSourceCreateImageAtIndex(src, 0, nil)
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

    guard let observations = request.results else { return [] }

    var results: [OCRResult] = []
    for obs in observations {
        guard let candidate = obs.topCandidates(1).first else { continue }
        let box = obs.boundingBox
        results.append(OCRResult(
            text: candidate.string,
            x: Double(box.origin.x),
            y: Double(1.0 - box.origin.y - box.height),
            width: Double(box.width),
            height: Double(box.height),
            confidence: candidate.confidence
        ))
    }

    results.sort { $0.y < $1.y }
    return results
}

// MARK: - AppleScript Helpers

func activateFindMy() {
    let script = "tell application \"FindMy\" to activate\ndelay 2"
    var error: NSDictionary?
    NSAppleScript(source: script)?.executeAndReturnError(&error)
}

func clickItemsTab() {
    let script = """
    tell application "System Events"
        tell process "FindMy"
            set frontmost to true
            delay 0.5
            try
                set tabGroups to every tab group of every group of every group of every group of every group of every group of every group of every group of every group of every group of every group of every group of every group of window 1
                repeat with tg in tabGroups
                    repeat with innerTg in tg
                        try
                            set rbs to every radio button of innerTg
                            repeat with rb in rbs
                                if title of rb is "Items" then
                                    click rb
                                    return
                                end if
                            end repeat
                        end try
                    end repeat
                end repeat
            end try
        end tell
    end tell
    """
    var error: NSDictionary?
    NSAppleScript(source: script)?.executeAndReturnError(&error)
}

// MARK: - Output

func outputJSON(_ results: [OCRResult]) {
    let encoder = JSONEncoder()
    encoder.outputFormatting = [.prettyPrinted, .sortedKeys]
    if let data = try? encoder.encode(results),
       let json = String(data: data, encoding: .utf8) {
        print(json)
    }
}

// MARK: - Main

let args = CommandLine.arguments
let command = args.count > 1 ? args[1] : "capture"

switch command {

case "capture":
    guard let rect = getWindowRect(processName: "FindMy") else {
        fputs("ERROR: Find My window not found. Is the app running?\n", stderr)
        Foundation.exit(1)
    }
    let tmpPath = NSTemporaryDirectory() + "findmy_ocr_\(ProcessInfo.processInfo.processIdentifier).png"
    defer { try? FileManager.default.removeItem(atPath: tmpPath) }

    guard captureRegion(x: rect.x, y: rect.y, w: rect.w, h: rect.h, to: tmpPath) else {
        fputs("ERROR: Screenshot failed\n", stderr)
        Foundation.exit(1)
    }
    guard let image = loadImage(from: tmpPath) else {
        fputs("ERROR: Could not load screenshot\n", stderr)
        Foundation.exit(1)
    }
    let results = performOCR(on: image)
    fputs("DEBUG: \(image.width)x\(image.height), \(results.count) text blocks\n", stderr)
    outputJSON(results)

case "screenshot":
    let outputPath = args.count > 2 ? args[2] : "/tmp/findmy_capture.png"
    guard let rect = getWindowRect(processName: "FindMy") else {
        fputs("ERROR: Find My window not found\n", stderr)
        Foundation.exit(1)
    }
    guard captureRegion(x: rect.x, y: rect.y, w: rect.w, h: rect.h, to: outputPath) else {
        fputs("ERROR: Screenshot failed\n", stderr)
        Foundation.exit(1)
    }
    fputs("Screenshot saved to \(outputPath)\n", stderr)

case "full":
    fputs("Activating Find My...\n", stderr)
    activateFindMy()
    fputs("Clicking Items tab...\n", stderr)
    clickItemsTab()
    Thread.sleep(forTimeInterval: 2.0)

    guard let rect = getWindowRect(processName: "FindMy") else {
        fputs("ERROR: Find My window not found\n", stderr)
        Foundation.exit(1)
    }
    let tmpPath = NSTemporaryDirectory() + "findmy_ocr_\(ProcessInfo.processInfo.processIdentifier).png"
    defer { try? FileManager.default.removeItem(atPath: tmpPath) }

    guard captureRegion(x: rect.x, y: rect.y, w: rect.w, h: rect.h, to: tmpPath) else {
        fputs("ERROR: Screenshot failed\n", stderr)
        Foundation.exit(1)
    }
    guard let image = loadImage(from: tmpPath) else {
        fputs("ERROR: Could not load screenshot\n", stderr)
        Foundation.exit(1)
    }
    let results = performOCR(on: image)
    fputs("DEBUG: \(image.width)x\(image.height), \(results.count) text blocks\n", stderr)
    outputJSON(results)

case "activate":
    activateFindMy()
    fputs("Find My activated\n", stderr)

case "items":
    clickItemsTab()
    fputs("Items tab clicked\n", stderr)

default:
    fputs("""
    Usage: swift findmy_ocr.swift [command]

    Commands:
      capture     Capture Find My window + OCR (default)
      screenshot  Save screenshot to file
      full        Activate → Items tab → capture → OCR
      activate    Open Find My
      items       Click Items tab

    Output: JSON array of OCR results
    """, stderr)
    Foundation.exit(1)
}
