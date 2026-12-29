import Cocoa
let folder = URL(fileURLWithPath: "build/DeskRelay.iconset")
try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
for n in [16,32,128,256,512] {
    for scale in [1,2] {
        let size = n * scale
        let rep = NSBitmapImageRep(bitmapDataPlanes:nil,pixelsWide:size,pixelsHigh:size,bitsPerSample:8,
            samplesPerPixel:4,hasAlpha:true,isPlanar:false,colorSpaceName:.deviceRGB,bytesPerRow:0,bitsPerPixel:0)!
        NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: rep)!
        let context = NSGraphicsContext.current!.cgContext
        context.scaleBy(x: CGFloat(size)/1024, y: CGFloat(size)/1024)
        let base = NSBezierPath(roundedRect: NSRect(x:56,y:56,width:912,height:912), xRadius:212,yRadius:212)
        NSGradient(starting:NSColor(srgbRed:0.05,green:0.08,blue:0.13,alpha:1),
                   ending:NSColor(srgbRed:0.14,green:0.27,blue:0.33,alpha:1))!.draw(in:base,angle:75)
        NSColor(srgbRed:0.47,green:0.95,blue:0.79,alpha:1).set()
        for (index,height) in [132,292,486,250,362,150].enumerated() {
            let rect = NSRect(x:196 + index*112,y:512-height/2,width:72,height:height)
            NSBezierPath(roundedRect:rect,xRadius:36,yRadius:36).fill()
        }
        NSColor.white.set()
        NSBezierPath(roundedRect:NSRect(x:291,y:171,width:442,height:49),xRadius:24,yRadius:24).fill()
        let filename = "icon_\(n)x\(n)" + (scale == 2 ? "@2x" : "") + ".png"
        try rep.representation(using:.png,properties:[:])!.write(to:folder.appendingPathComponent(filename))
        NSGraphicsContext.current = nil
    }
}
