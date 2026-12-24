import Foundation
import Vision
let request = VNRecognizeTextRequest()
request.recognitionLevel = .accurate
request.recognitionLanguages = ["zh-Hans", "en-US"]
request.usesLanguageCorrection = false
do {
    try VNImageRequestHandler(url: URL(fileURLWithPath: CommandLine.arguments[1])).perform([request])
    let rows = (request.results ?? []).compactMap { line -> [String:Any]? in
        guard let r = line.topCandidates(1).first else { return nil }
        let b = line.boundingBox
        return ["text":r.string, "confidence":r.confidence, "box":[b.minX,1-b.maxY,b.width,b.height]]
    }
    FileHandle.standardOutput.write(try JSONSerialization.data(withJSONObject:rows))
} catch {
    FileHandle.standardError.write(Data(error.localizedDescription.utf8))
    exit(1)
}
