using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Speech.Recognition;
using System.Speech.Synthesis;
using System.Text;
using System.Web.Script.Serialization;
using System.Windows.Automation;

class SkyBridge {
    static JavaScriptSerializer json = new JavaScriptSerializer();
    static void Send(object o) { Console.WriteLine(json.Serialize(o)); }
    // The shell has selected the exact path. Verify that the visible item
    // under the pointer is that same selection before accepting a click.
    static void ExplorerItem(IntPtr hwnd) {
        var root=AutomationElement.FromHandle(hwnd);
        var expected=json.Deserialize<string[]>(Console.ReadLine());
        var filter=new AndCondition(
            new PropertyCondition(AutomationElement.ControlTypeProperty,ControlType.ListItem),
            new PropertyCondition(SelectionItemPattern.IsSelectedProperty,true));
        foreach(AutomationElement item in root.FindAll(TreeScope.Descendants,filter)) {
            var c=item.Current;
            if(c.IsOffscreen || !c.IsEnabled || !expected.Contains(c.Name)) continue;
            var box=c.BoundingRectangle;
            if(box.Width<10 || box.Height<8) continue;
            var point=new System.Windows.Point((int)(box.Left+Math.Min(box.Width/2,45)),
                                               (int)(box.Top+box.Height/2));
            var hit=AutomationElement.FromPoint(point);
            for(int i=0;hit!=null && i<6;i++,hit=TreeWalker.RawViewWalker.GetParent(hit)) {
                if(Automation.Compare(hit,item)) {
                    Send(new[]{(int)point.X,(int)point.Y});
                    return;
                }
            }
        }
        Send(null);
    }
    static bool Inside(AutomationElement e, AutomationElement root, int pid) {
        for (int i=0; e!=null && i<48; i++) {
            if (e.Current.ProcessId!=pid || e.Current.IsPassword) return false;
            if (Automation.Compare(e, root)) return true;
            e=TreeWalker.RawViewWalker.GetParent(e);
        }
        return false;
    }
    static void Window(string[] args) {
        IntPtr hwnd = new IntPtr(long.Parse(args[1]));
        int pid = int.Parse(args[2]);
        using (var process=Process.GetProcessById(pid)) {
            var root=AutomationElement.FromHandle(hwnd);
            if(root.Current.ProcessId!=pid || root.Current.Name!=Console.ReadLine())
                throw new Exception("Window changed. Select it again.");
            string title=root.Current.Name;
            var elements=new List<AutomationElement>();
            var rows=new List<object>();
            var queue=new Queue<AutomationElement>();
            queue.Enqueue(root);
            var walker=TreeWalker.ControlViewWalker;
            int visited=0;
            while(queue.Count>0 && visited++<350 && elements.Count<80) {
                var e=queue.Dequeue();
                var c=e.Current;
                if(c.ProcessId!=pid || c.IsPassword || c.IsOffscreen) continue;
                if(e!=root && c.IsEnabled && Inside(e,root,pid)) {
                    object p;
                    bool invoke=e.TryGetCurrentPattern(InvokePattern.Pattern,out p);
                    bool edit=c.ControlType==ControlType.Edit && e.TryGetCurrentPattern(ValuePattern.Pattern,out p)
                              && !((ValuePattern)p).Current.IsReadOnly;
                    if(invoke || edit || !String.IsNullOrWhiteSpace(c.Name)) {
                        rows.Add(new {id=elements.Count,name=c.Name.Substring(0,Math.Min(140,c.Name.Length)),
                                      x=(int)(c.BoundingRectangle.Left+c.BoundingRectangle.Width/2), y=(int)(c.BoundingRectangle.Top+c.BoundingRectangle.Height/2), role=c.ControlType.ProgrammaticName, invoke, edit});
                        elements.Add(e);
                    }
                }
                for(var child=walker.GetFirstChild(e);child!=null && queue.Count<350;child=walker.GetNextSibling(child))
                    queue.Enqueue(child);
            }
            Send(rows);
            string line=Console.ReadLine();
            if(line==null) return;
            var action=json.Deserialize<Dictionary<string,string>>(line);
            int index=int.Parse(action["id"]);
            var target=elements[index];
            var current=target.Current;
            if(process.HasExited || !Automation.Compare(root,AutomationElement.FromHandle(hwnd)) ||
               root.Current.Name!=title || !Inside(target,root,pid) || current.IsOffscreen ||
               !current.IsEnabled || current.Name!=action["name"] ||
               current.ControlType.ProgrammaticName!=action["role"])
                throw new Exception("Target changed. Please retry.");
            if(action["action"]=="invoke")
                ((InvokePattern)target.GetCurrentPattern(InvokePattern.Pattern)).Invoke();
            else if(action["action"]=="edit" && current.ControlType==ControlType.Edit)
                ((ValuePattern)target.GetCurrentPattern(ValuePattern.Pattern)).SetValue(action["text"]);
            else throw new Exception("Unsupported action.");
            Send("Requested action dispatched.");
        }
    }
    static void Talk(bool test) {
        using(var synth=new SpeechSynthesizer())
        using(var rec=new SpeechRecognitionEngine()) {
            rec.LoadGrammar(new DictationGrammar());

            string line;
            while((line=Console.ReadLine())!=null) {
                string text=json.Deserialize<string>(line);
                if(text.Length>0 && !test) { synth.Speak(text); Send(""); continue; }
                using(var wav=new MemoryStream()) {
                    if(test) {
                        synth.SetOutputToWaveStream(wav);
                        synth.Speak(text);
                        synth.SetOutputToNull();
                        wav.Position=0;
                        rec.SetInputToWaveStream(wav);
                    }
                    else rec.SetInputToDefaultAudioDevice();
                    var answer=rec.Recognize(TimeSpan.FromSeconds(6));
                    Send(answer==null ? "" : answer.Text);
                    rec.SetInputToNull();
                }
            }
        }
    }
    [System.Runtime.InteropServices.DllImport("user32.dll")]
    static extern bool SetProcessDPIAware();
    [System.Runtime.InteropServices.DllImport("user32.dll")]
    static extern bool SetProcessDpiAwarenessContext(IntPtr dpiContext);

    static void UiaLoop() {
        string line;
        var walker=TreeWalker.ControlViewWalker;
        while((line=Console.ReadLine())!=null) {
            var rows=new List<object>();
            try {
                var parts=line.Trim().Split(' ');
                IntPtr hwnd=new IntPtr(long.Parse(parts[0]));
                bool crossPid=parts.Length>1 && parts[1]=="1";
                var root=AutomationElement.FromHandle(hwnd);
                if(root!=null) {
                    int rootPid=root.Current.ProcessId;
                    var queue=new Queue<AutomationElement>();
                    queue.Enqueue(root);
                    int visited=0;
                    while(queue.Count>0 && visited++<1500 && rows.Count<85) {
                        var e=queue.Dequeue();
                        var c=e.Current;
                        if(c.IsPassword || c.IsOffscreen) continue;
                        if(!crossPid && c.ProcessId!=rootPid) continue;
                        if(e!=root && c.IsEnabled) {
                            var box=c.BoundingRectangle;
                            if(!box.IsEmpty && box.Width>=6 && box.Height>=6 && !String.IsNullOrWhiteSpace(c.Name)) {
                                string role=c.ControlType.ProgrammaticName;
                                if(role=="ControlType.Button" || role=="ControlType.Edit" || role=="ControlType.TabItem" ||
                                   role=="ControlType.MenuItem" || role=="ControlType.Hyperlink" || role=="ControlType.CheckBox" ||
                                   role=="ControlType.ComboBox" || role=="ControlType.ListItem" || role=="ControlType.RadioButton" ||
                                   role=="ControlType.Slider" || role=="ControlType.SplitButton" ||
                                   (role=="ControlType.Group" && c.AutomationId=="image" &&
                                    c.Name.EndsWith(" on Canvas",StringComparison.OrdinalIgnoreCase))) {
                                    rows.Add(new {
                                        name=c.Name.Substring(0,Math.Min(100,c.Name.Length)),
                                        x=(int)(box.Left+box.Width/2),
                                        y=(int)(box.Top+box.Height/2),
                                        w=(int)box.Width,
                                        h=(int)box.Height,
                                        role=role
                                    });
                                }
                            }
                        }
                        for(var child=walker.GetFirstChild(e);child!=null && queue.Count<1500;child=walker.GetNextSibling(child))
                            queue.Enqueue(child);
                    }
                }
            } catch { }
            Send(rows);
            Console.Out.Flush();
        }
    }

    static string Plain(string s) {
        var b=new StringBuilder();
        foreach(char ch in (s??"").ToLowerInvariant()) b.Append(Char.IsLetterOrDigit(ch) ? ch : ' ');
        return String.Join(" ",b.ToString().Split(new[]{' '},StringSplitOptions.RemoveEmptyEntries));
    }
    // Best named element on the whole loaded page, including parts below the fold.
    static void Find(IntPtr hwnd) {
        string want=Plain(json.Deserialize<string>(Console.ReadLine()));
        var words=want.Split(' ');
        if(want.Length<2) { Send(null); return; }
        var root=AutomationElement.FromHandle(hwnd);
        var cache=new CacheRequest();
        cache.Add(AutomationElement.NameProperty);
        cache.Add(AutomationElement.ControlTypeProperty);
        cache.Add(AutomationElement.IsPasswordProperty);
        cache.AutomationElementMode=AutomationElementMode.Full;
        var kinds=new OrCondition(
            new PropertyCondition(AutomationElement.ControlTypeProperty,ControlType.Hyperlink),
            new PropertyCondition(AutomationElement.ControlTypeProperty,ControlType.Button),
            new PropertyCondition(AutomationElement.ControlTypeProperty,ControlType.ListItem),
            new PropertyCondition(AutomationElement.ControlTypeProperty,ControlType.MenuItem),
            new PropertyCondition(AutomationElement.ControlTypeProperty,ControlType.CheckBox),
            new PropertyCondition(AutomationElement.ControlTypeProperty,ControlType.Text));
        AutomationElementCollection all;
        using(cache.Activate()) all=root.FindAll(TreeScope.Descendants,kinds);
        var hits=new List<KeyValuePair<double,AutomationElement>>();
        foreach(AutomationElement e in all) {
            if(e.Cached.IsPassword) continue;
            string name=Plain(e.Cached.Name);
            if(name.Length==0 || name.Length>300) continue;
            var have=name.Split(' ');
            if(!words.All(w=>have.Contains(w))) continue;
            double score=name==want ? 0 : 1+name.Length/300.0;
            if(e.Cached.ControlType==ControlType.Text) score+=.5;
            hits.Add(new KeyValuePair<double,AutomationElement>(score,e));
        }
        foreach(var hit in hits.OrderBy(h=>h.Key).Take(4)) {
            try {
                var e=hit.Value;
                var view=root.Current.BoundingRectangle;
                for(int turn=0;turn<2;turn++) {
                    var box=e.Current.BoundingRectangle;
                    int x=(int)(box.Left+Math.Min(box.Width/2,160)), y=(int)(box.Top+box.Height/2);
                    if(!box.IsEmpty && !e.Current.IsOffscreen && box.Width>=4 && box.Height>=4 && view.Contains(x,y)) {
                        Send(new {name=e.Current.Name,x,y});
                        return;
                    }
                    object p;
                    if(turn==1 || !e.TryGetCurrentPattern(ScrollItemPattern.Pattern,out p)) break;
                    ((ScrollItemPattern)p).ScrollIntoView();
                    System.Threading.Thread.Sleep(450);
                }
            } catch(ElementNotAvailableException) { } catch(InvalidOperationException) { }
        }
        Send(null);
    }

    static int Main(string[] args) {
        try { SetProcessDpiAwarenessContext(new IntPtr(-4)); } catch { }
        SetProcessDPIAware();
        Console.InputEncoding=new UTF8Encoding(false);
        Console.OutputEncoding=new UTF8Encoding(false);
        try {
            if(args[0]=="speak") {
                using(var synth=new SpeechSynthesizer()) {
                    string line;
                    while((line=Console.ReadLine())!=null) {
                        synth.Speak(json.Deserialize<string>(line));
                        Send("");
                    }
                }
            }
            else if(args[0]=="uia") UiaLoop();
            else if(args[0]=="devices") {
                using(var rec=new SpeechRecognitionEngine())
                using(var synth=new SpeechSynthesizer()) {
                    rec.SetInputToDefaultAudioDevice();
                    rec.SetInputToNull();
                    synth.SetOutputToDefaultAudioDevice();
                    Send(synth.Voice.Name);
                }
            }
            else if(args[0]=="find") Find(new IntPtr(long.Parse(args[1])));
            else if(args[0]=="item") ExplorerItem(new IntPtr(long.Parse(args[1])));
            else if(args[0]=="window") Window(args);
            else Talk(args[0]=="wav");
            return 0;
        } catch(Exception e) { Console.Error.WriteLine(e.Message); return 1; }
    }
}


