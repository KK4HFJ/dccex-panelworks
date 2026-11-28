"""The Instructable's text, as HTML per step, plus the images each step gets."""
import json
import re

REPO = "https://github.com/KK4HFJ/dccex-panelworks"
PW = "https://github.com/KK4HFJ/panelworks"
DCCEX = "https://dcc-ex.com"
RAW = "https://raw.githubusercontent.com/KK4HFJ/dccex-panelworks/main/images/"

TITLE = "DCC-EX Command Station Desk Panel: Throttles, Turnouts and Track Current With PanelWorks"

INTRO = f"""
<p>A <a href="{DCCEX}">DCC-EX</a> EX-CommandStation, an Arduino Mega or an ESP32 with a motor shield, runs a DCC layout for the price of a couple of locos, and it already works great with phone throttles and JMRI. What I wanted was a <b>desk panel</b>: one window on the shop PC that shows track power, how much current the MAIN track is drawing, two throttles, and the turnouts on a little track diagram I can click. So I built one with <a href="{PW}">PanelWorks</a>, my free Visual Basic-style panel builder for Python.</p>
<p>The panel talks to the command station in its own native language, the short commands in angle brackets like &lt;t 3 55 1&gt;, over a USB cable or over Wi-Fi. No JMRI, no extra libraries. It shows:</p>
<ul>
<li>MAIN and PROG track power, with lamps that follow what the station reports, and Join</li>
<li>MAIN current on a gauge and a 5-minute chart; a short circuit shows the moment it happens</li>
<li>Two throttles with 126-step speed, direction, stop, and F0-F5 named from the station's own roster (horn and whistle keys are momentary)</li>
<li>A big Emergency Stop All button</li>
<li>Turnouts on a track diagram: click the points to throw them, and the diagram follows if somebody throws one from a phone</li>
</ul>
<p>There's a pretend command station in the project too, so you can run the panel tonight with no layout at all, and a sketch that turns an ESP32-S3's onboard RGB LED into a railroad signal that obeys the panel. Everything is on GitHub: <a href="{REPO}">{REPO}</a></p>
"""

SUPPLIES = f"""
<ul>
<li>A DCC-EX EX-CommandStation running firmware 5.x, on either of DCC-EX's two recommended boards:<ul>
<li><b>Arduino Mega 2560</b>: DCC-EX's stable, best-supported platform. USB out of the box; add their Wi-Fi board for wireless.</li>
<li><b>ESP32-WROOM-32 board</b> (for example the WeMos D1 R32 in the Uno shape): cheaper, with Wi-Fi built in. It needs a few small shield changes because it runs at 3.3 V; DCC-EX's ESP32 page lists them.</li>
</ul></li>
<li>A motor shield: the Arduino Motor Shield R3 or the DCC-EX EX8874</li>
<li>A Windows, macOS or Linux PC, or a Raspberry Pi 4/5 with a desktop</li>
<li>Python 3.10 or newer, with Tkinter (the python.org installer includes it)</li>
<li><a href="{PW}">PanelWorks</a>, free and MIT-licensed (pip install panelworks)</li>
<li>The project files: <a href="{REPO}">{REPO}</a></li>
<li>Optional, for the signal test: an ESP32-S3 dev board with an onboard RGB LED (most DevKitC-1 boards have one)</li>
<li>No layout yet? Nothing else. The simulator stands in for the command station.</li>
</ul>
"""

STEPS = [
    ("How It Works", ["how-it-connects.png", "speed-byte.png"], """
<p>DCC-EX has a simple text protocol. Every command and every reply is a few characters inside angle brackets, and it's the same over the USB serial port (115200 baud) and over Wi-Fi (a TCP connection to port 2560). To run cab 3 forward at speed 55 of 126:</p>
<pre>&lt;t 3 55 1&gt;</pre>
<p>The station answers, to <b>every</b> connected client, with the loco's new state:</p>
<pre>&lt;l 3 0 184 1&gt;</pre>
<p>That's cab 3, slot 0, speed byte 184 and function map 1. The speed byte is the DCC one: bit 7 is the direction (128 = forward), and the rest is 0 for stop, 1 for emergency stop, and 2-127 for speeds 1-126. 184 - 128 = 56, which is speed 55. The function map has one bit per function, so 1 means F0 (the headlight) is on and 17 means F0 and F4.</p>
<p>Because every client gets the broadcast, the panel never assumes a click worked. It sends the command and moves the slider, lamp or turnout only when the station says so. A phone running Engine Driver on the same station moves this panel too.</p>
"""),
    ("The Command Station Side", [], f"""
<p>If you already run DCC-EX, there's nothing to change. The panel only uses commands every 5.x station understands, on any board. If you're starting out, the DCC-EX team's EX-Installer loads the firmware with a few clicks; their site walks through it: <a href="{DCCEX}">{DCCEX}</a></p>
<p><b>Mega or ESP32?</b> Both are on DCC-EX's recommended list, and the panel can't tell them apart.</p>
<ul>
<li><b>Arduino Mega 2560:</b> the stable, best-supported platform, and most motor shields just plug on. Wireless needs an add-on Wi-Fi board.</li>
<li><b>ESP32:</b> Wi-Fi built in and cheaper, but it runs at 3.3 V, so the motor shield needs a couple of jumper changes (IOREF to 3.3 V, and the current-sense pins moved). DCC-EX supports the ESP32-WROOM-32 module only; the S2, S3 and C3 aren't supported as command stations yet.</li>
</ul>
<p><b>USB:</b> plug the board into the PC and note the COM port in Device Manager (Windows), or the /dev/ttyACM0 or /dev/ttyUSB0 name on Linux and the Pi.</p>
<p><b>Wi-Fi:</b> the station either makes its own access point (join it and connect to the station's address on port 2560), or joins your network if you put your network in config.h before loading the firmware:</p>
<pre>#define ENABLE_WIFI true
#define WIFI_SSID "Your network name"
#define WIFI_PASSWORD "Your network passwd"
#define WIFI_HOSTNAME "dccex"
#define IP_PORT 2560</pre>
<p>Those are the names from DCC-EX's config.example.h. Port 2560 is the default, and it's also the port Engine Driver and other WiThrottle apps use, so the phone and the panel share the station happily.</p>
<p>To check the link before you start, open the Arduino IDE's Serial Monitor at 115200 baud (USB) and type &lt;s&gt;. The station answers with its version, board and motor shield. Close the Serial Monitor afterwards, because only one program can have the port open.</p>
"""),
    ("Install PanelWorks", [], f"""
<p>PanelWorks needs Python 3.10 or newer with Tkinter. On Windows, install Python from python.org and tick <b>Add python.exe to PATH</b>. On Raspberry Pi OS or Ubuntu, run <b>sudo apt install python3 python3-venv python3-tk git</b>.</p>
<p>Then make a private Python environment and install PanelWorks into it. On Windows:</p>
<pre>mkdir C:\\dev
cd C:\\dev
python -m venv pw
pw\\Scripts\\python -m pip install "panelworks[all]"</pre>
<p>On Linux, macOS or a Pi:</p>
<pre>mkdir -p ~/dev &amp;&amp; cd ~/dev
python3 -m venv pw
pw/bin/python -m pip install "panelworks[all]"</pre>
<p>The PanelWorks manual has the full installation chapter: <a href="{PW}">{PW}</a></p>
"""),
    ("Try It With the Simulator", ["panel-running.png"], f"""
<p>Get the project from GitHub, with git or the green <b>Code → Download ZIP</b> button:</p>
<pre>cd C:\\dev
git clone {REPO}.git
cd dccex-panelworks</pre>
<p><b>dccex_sim.py</b> is a pretend EX-CommandStation. It listens on port 2560 like the real Wi-Fi station, and answers the same commands in the same formats, which I took from the CommandStation-EX source code. It has two locos in its roster (cab 3, a GS-4 steamer, and cab 1225, a GP38-2), three turnouts, and a current draw that rises with speed and headlights. Start it in one Command Prompt:</p>
<pre>python dccex_sim.py</pre>
<p>and the panel in another:</p>
<pre>..\\pw\\Scripts\\python -m panelworks DCCEX.json --mcp none</pre>
<p>(On Linux and macOS: <b>../pw/bin/python -m panelworks DCCEX.json --mcp none</b>.) The link lamp turns green and shows the station's version. Click <b>Power ON</b>, pick cab 3 from Throttle A's list, click <b>Take loco</b>, and drag the speed slider. Tick F0 for the headlight and watch the current climb on the gauge and chart.</p>
<p>Type <b>short</b> and Enter in the simulator's window to put a dead short on MAIN for six seconds.</p>
"""),
    ("Point It at Your Command Station", ["designer-serial.png"], """
<p>The panel finds the station through one environment variable, <b>DCCEX_PORT</b>. Open the form in the designer and click <b>ser1</b> in the tray under the form to see why: its Port is</p>
<pre>${DCCEX_PORT:-socket://127.0.0.1:2560}</pre>
<p>That means "the DCCEX_PORT variable, or the simulator if it isn't set". The Serial control is PanelWorks' version of VB's MSComm, and it opens COM ports and TCP sockets the same way. Set the variable once. Windows (then open a new Command Prompt, because setx only affects new windows):</p>
<pre>setx DCCEX_PORT COM5
setx DCCEX_PORT socket://192.168.1.60:2560</pre>
<p>Linux, macOS or Pi (put it in ~/.bashrc to keep it):</p>
<pre>export DCCEX_PORT=/dev/ttyACM0
export DCCEX_PORT=socket://192.168.1.60:2560</pre>
<p>Use one or the other: the first line of each pair is USB, the second is Wi-Fi (use your station's address). Settings is 115200,n,8,1 for USB (Wi-Fi ignores it).</p>
<p>A Mega (and most ESP32 boards) resets when a program opens its USB port, and takes a few seconds to boot. The panel asks for the station's status straight away and again four seconds later, so whichever answer arrives first turns the lamp green. Unplug the cable and the lamp goes red; plug it back in and the Serial control reopens the port by itself.</p>
"""),
    ("Two Throttles, One Set of Code", ["designer-array.png"], """
<p>Throttle A and Throttle B are the same controls twice, built as VB-style <b>control arrays</b>. The speed sliders are sldSpeed(0) and sldSpeed(1), the speed readouts segSpeed(0) and segSpeed(1), and so on. The function keys are chkFn(0) to chkFn(5) for Throttle A and chkFn(10) to chkFn(15) for Throttle B, so the index tells the code both the throttle and the function number:</p>
<pre>def chkFn_Click(f, index):
    i, n = divmod(index, 10)          # throttle i, function n
    on = f.chkFn(index).Value
    send(f, f"&lt;F {cab[i]} {n} {on}&gt;")</pre>
<p>One procedure handles all twelve keys, and one sldSpeed_Change handles both sliders. Click any element in the designer and its Index shows in the property list.</p>
<p><b>Take loco</b> reads the address from the list (or whatever you type), labels F0-F5 from the station's roster, and sends &lt;t 3&gt;, which asks where the loco is now. The station's answer sets the slider, so taking a loco that's already running doesn't stop it.</p>
<p>Roster names that start with * are momentary in DCC-EX, like a horn. The panel turns those back off 0.8 seconds after you tick them, so a click is a toot.</p>
"""),
    ("The Code: Reading What the Station Says", ["code-window.png"], """
<p>Press F7 for the Code window. Every line from the station arrives in ser1_DataArrival, and a regular expression pulls out each &lt;...&gt; in it. The interesting one is the &lt;l&gt; broadcast:</p>
<pre>def loco(f, c, speed_byte, fmap):
    for i in throttle_of(c):
        fwd[i] = bool(speed_byte &amp; 0x80)
        dcc = speed_byte &amp; 0x7F
        speed = 0 if dcc &lt;= 1 else dcc - 1
        set_quietly(f.sldSpeed(i), "Value", speed)
        f.segSpeed(i).Value = speed
        for n in range(NFUNC):
            set_quietly(f.chkFn(i * 10 + n), "Value", (fmap &gt;&gt; n) &amp; 1)</pre>
<p><b>set_quietly</b> matters. Like VB, PanelWorks fires a slider's Change event when code sets its Value, and the Change handler sends a throttle command. Without the quiet flag, every broadcast would send a command, which would cause another broadcast, and you'd have a feedback loop on a 115200-baud link. The flag tells the event handlers "this is the station talking, don't answer".</p>
<p>Dragging a slider sends at most one &lt;t&gt; every 150 ms while you drag, and one more when you let go, so the serial link never floods.</p>
"""),
    ("Track Power, Current and Shorts", ["panel-short.png"], """
<p><b>Power ON</b> sends &lt;1&gt; and <b>Power OFF</b> sends &lt;0&gt;. The lamps follow the station's broadcasts: DCC-EX 5 reports each track (&lt;p1 A&gt;, &lt;p1 B&gt;) and then a summary (&lt;p1 MAIN&gt;, &lt;p1 PROG&gt;, or &lt;p1 JOIN&gt; when the programming track is joined to MAIN so you can drive on it).</p>
<p>A Timer sends &lt;JI&gt; once a second. The station answers with the current on each track in milliamps, &lt;jI 524 4&gt;, which goes on the gauge and the chart. When the panel connects it also sends &lt;JG&gt;, and the trip current in the reply (5000 mA for the EX8874 shield) sets the gauge's full scale and its yellow and red zones.</p>
<p>When a track is shorted, DCC-EX cuts its power and reports -1 for that track. The panel shows <b>SHORT on MAIN</b> in red and the chart drops to zero. The station retries by itself, waiting longer each time, so clear the short (usually a loco across a gap or a dropped screwdriver) and it comes back on. In the screenshot I typed "short" into the simulator.</p>
<p><b>Emergency Stop All</b> sends &lt;!&gt;. Every loco's speed byte goes to 1 (or 129 going forward), which tells the decoders to stop at once, ignoring momentum. Use the throttle's Stop button for a normal stop.</p>
"""),
    ("Turnouts on a Track Diagram", ["turnouts.png"], """
<p>The track diagram is a <b>PictureBox</b>, drawn in code with Line, Circle and Print, the same drawing commands VB had. Each turnout has a blue dot at its points, and the green leg shows the route it's set for.</p>
<p>When the panel connects it sends &lt;JT&gt; to list the turnouts, then &lt;JT 2&gt; for each one, and the station answers with the state and the description from your EXRAIL TURNOUT(...) line: &lt;jT 2 T "Siding"&gt;. Clicking a dot sends &lt;T 2 1&gt; to throw it (0 closes it). The diagram redraws only when the station broadcasts &lt;H 2 1&gt; back, so a turnout thrown from a phone or by an EXRAIL route shows here too.</p>
<p>To fit your layout, edit the TRACK table at the top of DCCEX.py: the turnout ID, the pixel position of its points, and the end of each leg. Turnouts the station doesn't know about stay grey.</p>
"""),
    ("Bench Test: an ESP32-S3 Signal That Obeys the Panel", ["s3-signal-yellow.jpg"], """
<p>Before trusting the panel on a layout, I wanted to see it drive real hardware over a real USB port. An ESP32-S3 can't run DCC-EX as a command station, but it makes a good bench stand-in: the sketch <b>firmware/dccex_s3_test</b> answers the panel's &lt;...&gt; commands exactly like the station does, and shows the result on the board's onboard RGB LED as a railroad signal protecting turnout 2, the siding switch:</p>
<ul>
<li><b>Red</b>: stop. MAIN track power is off, or Emergency Stop All was pressed (it stays red until a throttle moves again).</li>
<li><b>Yellow</b>: turnout 2 is thrown, so the route diverges into the siding.</li>
<li><b>Green</b>: clear. Power is on and turnout 2 is closed.</li>
<li>A short dark blink whenever a turnout command is accepted.</li>
</ul>
<p>To try it, open the sketch in the Arduino IDE, choose <b>ESP32S3 Dev Module</b>, set <b>USB CDC On Boot: Enabled</b>, and check RGB_PIN at the top (48 on most DevKitC-1 boards, 38 on the v1.1). Upload it (if the board doesn't answer afterwards, press its RESET button once: some S3 boards stay in the bootloader after an upload), set DCCEX_PORT to the S3's COM port, and start the panel. The status line reads BENCH-TEST, the signal is red, and Power ON turns it green. Click turnout 2 on the track diagram and it goes yellow.</p>
<p>The photo is my S3 showing yellow after I threw turnout 2 from the panel (the phone camera washes the yellow out; by eye it's clearly amber). I ran the whole sequence on Windows 11: red at start, green at Power ON, yellow and back to green on turnout 2, red on Emergency Stop All, green again when a throttle moved, red at Power OFF. Unplugging the S3 turns the panel's link lamp red, and plugging it back in reconnects in under a second.</p><p>The S3 makes no DCC track signal, so nothing on the rails will move. It proves the panel, the serial link and the command parsing on real hardware.</p>
"""),
    ("Going Further", [], f"""
<ul>
<li><b>More throttles:</b> copy a throttle frame in the designer and give the new controls index 2 (and chkFn(20) to chkFn(25)), then set THROTTLES = 3.</li>
<li><b>On your phone:</b> python -m panelworks DCCEX.json --web --pin 4321 serves the same panel to a phone on your Wi-Fi, PIN-protected.</li>
<li><b>With Claude:</b> run the panel without --mcp none and it's also an MCP server. Claude can read the current and press buttons ("what's MAIN drawing, and throw turnout 2").</li>
<li><b>Logging:</b> add a Data control and log the MAIN current once a minute to see which loco is the power hog.</li>
<li><b>A real lineside signal:</b> an ESP32 can join the station's Wi-Fi on port 2560, listen for the &lt;H 2 1&gt; broadcasts, and drive a signal head on the layout, using the same parsing as the bench sketch.</li><li><b>Make it a program:</b> File → Make EXE packages the panel as one file that runs without Python installed.</li>
</ul>
<p><b>What I tested:</b> every button, slider, function key, turnout and readout, against the simulator and over real USB against the ESP32-S3 bench board (Windows 11, ESP32 Arduino core 3.3.12, PanelWorks 1.0.0 from PyPI), driven through PanelWorks' MCP server. Both answer in the formats of the CommandStation-EX 5.x source. I haven't run it against a full EX-CommandStation on track yet; if yours answers differently, tell me in the comments or open an issue.</p>
<p>All the code, the simulator and these screenshots are MIT-licensed on GitHub: <a href="{REPO}">{REPO}</a>. DCC-EX is its own open-source project, and this panel isn't affiliated with it.</p>
<p>73, Steve KK4HFJ</p>
"""),
]


def one_line(html):
    """Instructables turns every newline in a step body into <br>, so a newline between
    <li> tags shows as an empty bullet. Keep newlines only inside <pre>, as explicit <br>."""
    parts = re.split(r"(<pre>.*?</pre>)", html.strip(), flags=re.S)
    out = []
    for part in parts:
        if part.startswith("<pre>"):
            out.append(part.replace("\n", "<br>"))
        else:
            out.append(re.sub(r">\s+<", "><", part).replace("\n", " "))
    return "".join(out)


if __name__ == "__main__":
    data = {"title": TITLE, "intro": one_line(INTRO), "supplies": one_line(SUPPLIES),
            "steps": [{"title": t, "images": [RAW + i for i in imgs], "html": one_line(h)} for t, imgs, h in STEPS],
            "cover": RAW + "panel-running.png", "intro_images": [RAW + "panel-running.png"]}
    json.dump(data, open("instructable.json", "w"), indent=1)
    print(len(TITLE), "chars in title;", len(data["steps"]), "steps")
