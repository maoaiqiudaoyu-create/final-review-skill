// Local, opt-in evidence for a uniquely named disposable Word copy.
// No key events, screen coordinates, global preferences or physical print action.
import AppKit
import Foundation
import ApplicationServices
func stop(_ reason:String)->Never {print("WPS 未验",reason);exit(1)}
func value(_ e:AXUIElement,_ key:String)->CFTypeRef? {
    var result:CFTypeRef?
    return AXUIElementCopyAttributeValue(e,key as CFString,&result) == .success ? result:nil
}
func children(_ e:AXUIElement,_ key:String="AXChildren")->[AXUIElement] {
    value(e,key) as? [AXUIElement] ?? []
}
func str(_ e:AXUIElement,_ key:String)->String { (value(e,key) as? String) ?? "" }
func tree(_ e:AXUIElement,_ depth:Int=0)->[AXUIElement] {
    if depth>15 {return []}
    return [e]+children(e).flatMap{tree($0,depth+1)}
}
func single(_ elements:[AXUIElement],_ reason:String)->AXUIElement {
    guard elements.count==1 else {stop(reason)}
    return elements[0]
}
func byID(_ nodes:[AXUIElement],_ id:String)->AXUIElement {
    single(nodes.filter{str($0,"AXIdentifier")==id},id)
}
func press(_ button:AXUIElement) {
    let id=str(button,"AXIdentifier")
    guard id != "PDPrint",str(button,"AXRole")=="AXButton",
          !str(button,"AXTitle").hasPrefix("打印") else {stop("未授权的按钮")}
    _=AXUIElementPerformAction(button,"AXPress" as CFString)
}
let args=CommandLine.arguments
guard args.count==3,AXIsProcessTrusted(),CGPreflightScreenCaptureAccess() else {stop("权限或参数")}
let base=URL(fileURLWithPath:args[1]).standardizedFileURL
let desktop=FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("Desktop")
let action=args[2], stem=base.lastPathComponent, name=stem+".docx"
let src=base.appendingPathComponent(name), dst=base.appendingPathComponent(stem+".pdf")
let fm=FileManager.default
guard stem.range(of:"^CRB2-[a-f0-9]{20}$", options:.regularExpression) != nil,
      base.path.hasPrefix(desktop.path+"/"), fm.fileExists(atPath:src.path),
      src.resolvingSymlinksInPath().path==src.path else { stop("仅允许桌面工作目录下的唯一隔离副本") }
if action=="preflight" {print("ok");exit(0)}
guard let app=NSRunningApplication.runningApplications(withBundleIdentifier:"com.kingsoft.wpsoffice.mac").first
    else {stop("未打开")}
let a=AXUIElementCreateApplication(app.processIdentifier)
let windows=children(a,"AXWindows")
func matches(_ w:AXUIElement)->Bool{
    let t=str(w,"AXTitle")
    return t==name || t==name+"（预览）" || t.hasPrefix(name+" - ")
}
let w=single(windows.filter{matches($0)},"目标副本未置于 WPS 当前标签")
let active=app.isActive
let sheets=children(w,"AXSheets")
let idle=windows.count==1 && sheets.isEmpty
let nodes=tree(w)
let preview=nodes.contains{str($0,"AXValue")=="打印预览"}
if action=="state" {
    let total=nodes.map{str($0,"AXValue")}.first{$0.hasPrefix("/共") && $0.hasSuffix("页")} ?? ""
    let zoom=nodes.map{str($0,"AXTitle")}.first{$0.hasSuffix("%")} ?? ""
    print(idle ? (preview ? "preview":"doc"):"modal",total,zoom)
    exit(0)
}
if ["preview","close","panel"].contains(action) {
    guard idle,!preview,matches(w) else {stop("有其他对话框或文档")}
    if !active {_=app.activate(options:[]);print("retry-active");exit(0)}
    // The ellipsis menu opens a dialog. The dialog's print button is never used.
    let choice=["preview":"打印预览...","close":"关闭","panel":"打印..."][action]!
    guard let bar=value(a,"AXMenuBar") else {stop("无菜单")}
    let item=single(tree(bar as! AXUIElement).filter{str($0,"AXRole")=="AXMenuItem" && str($0,"AXTitle")==choice},choice)
    guard matches(w),children(a,"AXWindows").count==1,app.isActive else {stop("窗口已改变")}
    _=AXUIElementPerformAction(item,"AXPress" as CFString)
    print(choice)
} else if action=="exit-preview" {
    guard idle,preview,matches(w) else {stop("尚未进入预览")}
    press(single(nodes.filter{str($0,"AXRole")=="AXButton" && [str($0,"AXTitle"),str($0,"AXDescription")].contains("退出预览")},"退出预览"))
} else if ["screen","preview-screen"].contains(action) {
    guard idle,preview==(action=="preview-screen") else{stop("显示模式错误")}
    let list=CGWindowListCopyWindowInfo([.optionOnScreenOnly,.excludeDesktopElements],kCGNullWindowID) as? [[String:Any]] ?? []
    let found=list.filter{($0["kCGWindowOwnerPID"] as? Int32)==app.processIdentifier && ($0["kCGWindowName"] as? String ?? "").hasPrefix(name)}
    let out=base.appendingPathComponent(action+".png")
    guard found.count==1,let wid=found[0]["kCGWindowNumber"] as? Int,!fm.fileExists(atPath:out.path),matches(w) else{stop("无法绑定副本窗口")}
    let proc=Process()
    proc.executableURL=URL(fileURLWithPath:"/usr/sbin/screencapture")
    proc.arguments=["-l",String(wid),"-o","-x",out.path]
    try proc.run()
    proc.waitUntilExit()
    guard proc.terminationStatus==0,matches(w) else{stop("窗口证据无效")}
} else {
    guard windows.count==2,matches(w),!fm.fileExists(atPath:dst.path) else{stop("副本或保存对话框不符")}
    let panel=byID(windows,"PDPrintPanel")
    let controls=tree(panel)
    let saves=controls.filter{str($0,"AXIdentifier")=="save-panel"}
    if action=="local-pdf" {
        guard saves.isEmpty else{stop("已在保存窗口")}
        let button=single(controls.filter{str($0,"AXRole")=="AXButton" && [str($0,"AXTitle"),str($0,"AXDescription")].contains("PDF")},"PDF")
        // PREnd is an inactive range field and may read 1 for a 16-page document.
        let allPages=byID(controls,"PRAll")
        let pages=(str(allPages,"AXTitle")+str(allPages,"AXDescription")).filter{$0.isNumber}
        guard !pages.isEmpty, (value(allPages,"AXValue") as? Int)==1 else{stop("无法确认全部页面")}
        print("pages",pages)
        press(button)
        exit(0)
    }
    let save=single(saves,"仅允许系统保存面板")
    let fields=tree(save)
    let namefield=byID(fields,"saveAsNameTextField")
    guard [name,name+".pdf",stem,stem+".pdf"].contains(str(namefield,"AXValue")) else {stop("文件名有误")}
    if action=="set-name" {
        guard AXUIElementSetAttributeValue(namefield,"AXValue" as CFString,(stem+".pdf") as CFString) == .success else {stop("无法设名称")}
        let b=byID(fields,"NS_OPEN_SAVE_DISCLOSURE_TRIANGLE")
        if str(b,"AXDescription")=="显示更多选项" {_=AXUIElementPerformAction(b,"AXPress" as CFString)}
        exit(0)
    }
    let curr=str(byID(fields,"where popup"),"AXValue")
    let path=Array(base.pathComponents.dropFirst(desktop.pathComponents.count))
    let columns=tree(byID(fields,"ColumnView"))
    func choices(_ label:String)->[AXUIElement]{
        columns.filter{str($0,"AXRole")=="AXTextField" && str($0,"AXValue")==label}
    }
    if action=="next-folder" || action.hasPrefix("ancestor-") {
        if curr==stem {print("ready");exit(0)}
        // Open only a named ancestor of our private scratch directory.
        // Last location can be e.g. another version's results/wps. Never
        // infer that equal ancestor names refer to the same directory.
        let candidates: [String]
        if choices(stem).count==1 { candidates=[stem] }
        else if action.hasPrefix("ancestor-"),let counter=Int(action.dropFirst(9)) {
            let matches=path.dropLast().reversed().filter{$0 != curr && choices($0).count==1}
            guard counter>=0, counter < matches.count else{stop("无法安全定位目录")}
            candidates=[matches[counter]]
        }
        else if let i=path.firstIndex(of:curr),i+1 < path.count, choices(path[i+1]).count==1 {
            candidates=[path[i+1]]
        } else { candidates=Array(path.dropLast().reversed()) }
        guard let next=candidates.first(where:{$0 != curr && choices($0).count==1}) else {stop("请选择已授权桌面工作目录，不使用键盘输入路径")}
        let folder=choices(next)[0]
        print("folder",path.firstIndex(of:next)!)
        _=AXUIElementPerformAction(folder,"AXOpen" as CFString)
    } else if action=="save-pdf" {
        let ok=byID(fields,"OKButton")
        if !active {_=app.activate(options:[]);print("retry-active");exit(0)}
        guard (value(ok,"AXEnabled") as? Bool)==true else{stop("PDF 保存按钮不可用")}
        guard curr==stem,str(namefield,"AXValue")==dst.lastPathComponent, str(ok,"AXTitle")=="保存",
              matches(w),!fm.fileExists(atPath:dst.path),str(save,"AXIdentifier")=="save-panel" else {stop("拒绝写入非目标位置")}
        print("save PDF",dst.lastPathComponent)
        press(ok)
    } else {stop("未知操作")}
}
