// Local OCR for a single PNG. No file names or network service required.
import Foundation
import Vision
let bytes = FileHandle.standardInput.readDataToEndOfFile()
let request = VNRecognizeTextRequest()
request.recognitionLevel = .accurate
request.recognitionLanguages = ["zh-Hans", "en-US"]
request.usesLanguageCorrection = false
do {
    try VNImageRequestHandler(data: bytes, options: [:]).perform([request])
    for item in request.results ?? [] {
        if let line = item.topCandidates(1).first { print(line.string) }
    }
} catch {
    exit(1)
}
