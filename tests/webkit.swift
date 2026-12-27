import AppKit
import WebKit

let app = NSApplication.shared
app.setActivationPolicy(.prohibited)
let web = WKWebView(frame: NSRect(x:0,y:0,width:1200,height:900))
let path = URL(fileURLWithPath:CommandLine.arguments[1],isDirectory:true)
let pages = ["review.html","几何/review.html","缺图/review.html"]
var page = 0
func loadPage() {
    let url = path.appendingPathComponent(pages[page])
    web.loadFileURL(url,allowingReadAccessTo:url.deletingLastPathComponent())
}
class Observer: NSObject, WKNavigationDelegate {
    func webView(_ view: WKWebView, didFinish navigation: WKNavigation!) {
        if page == 0 {
            DispatchQueue.main.asyncAfter(deadline: .now()+0.2) {
                view.takeSnapshot(with:nil) { image, error in
                    if let url = ProcessInfo.processInfo.environment["SHIXING_SNAPSHOT"],
                       let tiff = image?.tiffRepresentation,
                       let png = NSBitmapImageRep(data:tiff)?.representation(using:.png,properties:[:]) {
                        try? png.write(to:URL(fileURLWithPath:url))
                    }
                }
            }
        }
        let js = """
        const draws = [];
        const realDraw = CanvasRenderingContext2D.prototype.drawImage;
        CanvasRenderingContext2D.prototype.drawImage = function(img,...args){
          draws.push([this.canvas.id,...args]);
          return realDraw.call(this,img,...args);
        };
        const issues=[];
        window.addEventListener('error',e=>issues.push(e.message));
        const wait = ms => new Promise(resolve => setTimeout(resolve,ms));
        const $ = id => document.getElementById(id);
        const stage = $('stage'), slider = $('slider');
        const check = (ok,msg) => { if(!ok) throw Error(msg); };
        async function ready(){
          for(let i=0;i<100;i++){
            if ([...document.images].every(img=>img.complete)) break;
            await wait(30);
          }
          await wait(80);
        }
        await ready();
        const previous = async () => {
          $('source').value='previous';
          $('source').dispatchEvent(new Event('change'));
          await ready();
        };
        await wait(450);
        check($('sample').textContent.includes('合成'),'label');
        if (index===0){
          check(!slider.hidden && stage.classList.contains('wipe'),'wipe inactive '+$('notice').textContent);
          check($('coverage').textContent.includes('未提供'),'missing coverage');
          const a=$('c1'), b=$('c2');
          check(a.width>0 && a.width===b.width && a.height===b.height,'canvas size');
          check(Math.abs(a.width-a.getBoundingClientRect().width*devicePixelRatio)<1,'resolution');
          const pos=$('coords').textContent;
          const wheel = dx => new WheelEvent('wheel',{deltaX:dx,deltaY:4,bubbles:true,cancelable:true});
          check(!stage.dispatchEvent(wheel(143)) && +slider.value>50,'horizontal swipe');
          check(stage.dispatchEvent(wheel(1)),'vertical scroll intercepted');
          slider.value='23'; slider.dispatchEvent(new Event('input'));
          check(getComputedStyle($('left')).clipPath.includes('77%'),'clip');
          const img=$('right').querySelector('img'), rect=img.getBoundingClientRect();
          const pointer=(type,x)=>img.dispatchEvent(new PointerEvent(type,{
            pointerId:7,isPrimary:true,bubbles:true,button:0,clientX:rect.x+rect.width*x,
            clientY:rect.y+rect.height*.3}));
          // DOM-generated pointer IDs do not have native OS capture.
          pointer('pointerdown',.2);pointer('pointermove',.65);pointer('pointerup',.65);
          check(+slider.value===65,'pointer drag');
          pointer('pointerdown',.2);pointer('pointerup',.2);
          check(pos!==$('coords').textContent,'crop selection');
          const xy = $('coords').textContent.match(/\u{005C}d+/g).map(Number);
          const x=xy[0], y=xy[1];
          const expected=[x,y,a.width,a.height,0,0,a.width,a.height];
          check(JSON.stringify(draws.slice(-2))===JSON.stringify([['c1',...expected],['c2',...expected]]),'different crop rectangles');
          check(x===Math.max(0,Math.round(.2*2047-a.width/2)) && Math.abs(y-Math.max(0,Math.round(.3*1023-a.height/2)))<=1,'crop location');
          $('side').click(); check(slider.hidden && !$('detail').hidden,'side');
          $('wipe').click(); await previous();
          check(!slider.hidden && $('leftName').textContent==='上版','previous');
          check($('right').querySelector('img').naturalWidth===2048,'asset');
          check(document.documentElement.scrollWidth<=innerWidth,'overflow');
          check(!issues.length,issues.join(' '));
          return [devicePixelRatio,$('coords').textContent,getComputedStyle($('left')).clipPath];
        }
        if(index===1){
          check(slider.hidden && $('detail').hidden && $('wipe').disabled,'size mismatch');
          check($('coverage').querySelector('img').naturalWidth===512,'coverage');
          await previous();
          check(slider.hidden && $('detail').hidden && $('wipe').disabled && $('notice').textContent.includes('几何'),'geometry false');
          return $('notice').textContent;
        }
        check($('right').textContent.includes('缺失') && slider.hidden && $('detail').hidden,'missing image');
        return $('right').textContent;
        """
        view.callAsyncJavaScript(js,arguments:["index":page],in:nil,in:.page) { result in
            switch result {
            case .success(let value):
                print(pages[page],value)
                page += 1
                if page == pages.count { exit(0) }
                loadPage()
            case .failure(let error):
                print(error as NSError)
                exit(1)
            }
        }
    }
}
let observer = Observer()
web.navigationDelegate = observer
DispatchQueue.main.asyncAfter(deadline:.now()+30){print("timeout");exit(2)}
loadPage()
app.run()
