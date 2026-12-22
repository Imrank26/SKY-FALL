# Voice files

Restart Skyfall and click **Voice files** to listen locally with English Whisper. No API key is needed. Wait for Listening between requests. Talk also recognizes these commands, but it can send other requests to your selected provider.

1. Say "Open Downloads" or "Open D drive".
2. Say "List folders", then "Go inside invoices" or "Open number two".
3. Say "List files", "Open the newest PDF", "Find sales report" or "Open report dot PDF in Documents".
4. Say "Next page" for more results, "Go up" for the parent, "Go back" for the preceding location, or "Where am I" for the current path.
5. Say "Stop listening" or click Stop. Anyone within microphone range can issue commands while listening.

The folder history lasts for the voice session. Choices expire after 90 seconds. Searches compare names locally. Skyfall checks current and common user folders or a named drive, up to six levels, 30,000 entries or four seconds. Start closer to the target to narrow a search. Exact local paths work for accessible files and folders. Hidden system areas, links, network shares and excluded environment files are outside automatic search.

Skyfall moves the pointer when it can verify the selected Explorer item. Keep the mouse still. If Explorer cannot be verified before moving, Skyfall can open the exact path directly. Text files open in Notepad. Other file types use the Windows association and may require choosing an app. Unfamiliar file types require a confirmation. No administrator privileges are requested.

# Instant actions

With Hands-free mouse and Instant actions on, Windows handles everyday requests directly, with no screenshot or model call: open any installed app, open a website, search Google or YouTube, open a new tab, and close, minimize, maximize or restore a window. You can chain them: "Open Chrome and search YouTube for lofi". If any part is unclear, the whole request goes to the vision model. Shortcuts such as zoom in, next tab, go back, reload and undo also run directly (go back and reload need a browser in front). Skyfall stays silent after an instant action so it can listen again at once, and speaks if one fails. Closing a window never answers a save prompt. Untick Instant actions to watch the pointer do these instead.

Talk only starts a task for speech that opens with a command word, so background talk is answered or ignored rather than acted on.

# The Talk question

Talk asks once what may leave this PC, then remembers your OK for that destination and Hands-free mouse setting. Choose Settings > Ask again before Talk to see it again.

# Scrolling, finding and playing

Say "scroll down", "scroll up a little", "scroll to the bottom" or "scroll until you see comments". If you ask Skyfall to click something that isn't on screen, it looks through the rest of the page and scrolls for it. "Play a Justin Bieber song" looks up the first YouTube result and opens it, in the current tab if that is YouTube. The song name is sent to YouTube. With YouTube in front, "pause" and "play" control the video.

# The window

Press Start talking, or type a request and press Enter (Do it). With "Let Skyfall use the mouse on its own" ticked, typed requests run like spoken ones, without a console, and ask first only before deleting, sending, paying or shutting down. Everything else is under More options: model, capture speed, the other checkboxes, Practice run (formerly Preview), With console (formerly Live control), Dictate, Demo, Voice files and Private step.

# Fewer surprises

A speech detector drops noise before transcription, and repeated or stock phrases that the recognizer invents are discarded. Tick "Only when I say Skyfall" to ignore everything that doesn't start with the name. Before an action Skyfall's arrow flies to the spot first. The agent may press Return in Windows Search only when the text matches an installed app, and launches each app once per task, so it can't open stray web searches. "Close all the tabs" closes the browser window in front; name the browser to close all of its windows. "Open Chrome profile Work" opens that Chrome profile.

# Skyfall's cursor

While Skyfall listens or works, its own pointer travels with the mouse and says what it is doing, such as "Clicking Google Chrome". Rings show that it is listening, and a ripple marks each click. Pick Arrow, Ring, Comet or Off, and a color, in the Cursor menu. Clicks pass through it, and Windows leaves it out of the screenshots sent to the model.

# Follow-ups and feedback

Talk remembers the last six requests and results until it stops. Say "no, the other one", "close it and open Chrome instead", "did that work?" or "try again". Follow-ups and unclear speech are interpreted with one text-only call to your selected model: the words heard and the recent log are sent, not a screenshot. If Skyfall has to guess, it asks "Did you mean…?" and waits for yes. If a detail is missing it asks, and you have 30 seconds to answer.

After a task Skyfall says the result, or what it tried, which window is in front and what would help. When a task gets stuck it tries one other way, except for requests to delete, send, pay or shut down.

# OpenRouter and command shortcuts

Select OpenRouter in the model box. The default uses google/gemma-4-31b-it:free. You can enter openrouter: followed by another vision model ID. Other models may charge for use. Set OPENROUTER_API_KEY in the launching process or enter it in the masked prompt. Keep Remember on this PC checked to save your key in Windows Credential Manager for your Windows account. Choose Settings > Forget OpenRouter key to remove it. Blank selects local Ollama. No credential file is loaded.

Talk, Preview and general Live requests can send display images, instructions and labels to OpenRouter and the selected provider. Hide sensitive content first. If the provider fails before producing a command stream, Skyfall falls back to local Ollama with gemma4:e2b. Private step uses local Gemma with OpenRouter selected.

Type any shortcut below and press Live control, or say it during Talk. These named shortcuts run locally. Talk responds to any recognized voice while enabled. Stop it before leaving your computer.

* Open Paint and draw a house  -  creates a new PNG in Skyfall Art under your home directory and opens it in Paint.

* Open Downloads, Open Documents, Open Notepad, or Open D:\project  -  opens a common folder, supported app or explicit existing local directory.

* Trim video from 2 to 10 seconds, or Mute video  -  select a video in the file picker. FFmpeg writes a separate MP4 beside the source.

* Run task followed by an instruction during Talk  -  ends listening and hands the task to Live control. Confirm before screen sharing and control. For typed tasks omit the Run task prefix. Press Esc twice to stop a live agent.

# Skyfall for Windows

Double-click **Skyfall.cmd**. The first setup on another PC needs uv and Python 3.11+ with Tk. The launcher uses the local .win runtime. Start Ollama before using the default model. Install gemma4:e2b separately if needed.

1. **Offline demo** runs a fixed script through Freefall's parser and dry-run executor without using a model, microphone or display.

2. Type a task or choose **Dictate** for a single phrase using local English Whisper. Review the text. If the recognizer is unavailable, focus the task box and use Windows voice typing with Win+H.

3. **Preview** minimizes the panel and plans without injecting input. Try "Describe the visible buttons." Results appear when the run ends.

4. **Live control** opens a console. Type live there to authorize input, then switch to the target window. Watch for confirmation prompts. Press Esc twice within one second to stop. Keep the console open until the run finishes.

Both real modes capture the entire selected monitor. Close sensitive windows first. Hosted providers receive screenshots and task text and need credentials configured through the upstream provider settings. The default uses Ollama on localhost with the local decider. Check existing Freefall configuration for endpoint overrides. Task text appears in process arguments. Freefall retains task history and run logs locally. Do not enter secrets.

This Windows desktop preview uses Freefall's Python engine at 8fc22dd. It supports pointer and keyboard actions. Opening apps by name remains outside this launcher. The separate Rust client is documented in clients/windows.

Capture defaults to 2 fps instead of the engine's 4 fps. Raise it for faster screen changes. The Windows capture thread reuses one MSS context and reopens it on failure. Standalone grabs retain their original lifetime.

Run the offline check with .win\Scripts\python.exe skyfall.py --demo.

## Floating companion and voice

Drag the star to reposition the always-on-top companion. Use the arrow to restore the main panel. Click Talk and accept the microphone prompt to start a hands-free conversation. Whisper recognizes one English utterance at a time. The panel minimizes. Skyfall captures the display under your pointer after each phrase. It can use accessible control names from the active window and sends screenshots and text to the selected vision provider for visual requests. Hide sensitive content. Wait for Listening before talking. Say "stop listening" or click the floating Stop button. The last five exchanges provide context until the session ends. Try "Move the cursor to the top left" or "Click the Save button". With Hands-free mouse on, clicks, typing and tasks run without review; only requests to delete, send, pay or shut down ask first. With it off, the pointer moves and clicks, typing and scrolling wait for approval. Visually estimated positions can be wrong. Use one action per phrase. Dictate only fills the task box.

## Private step

Choose an open, non-minimized window from the dropdown. Enter a task and choose Private step. This uses a separate Windows UI Automation path. Only accessible labels and supported actions are sent to local Ollama. No desktop screenshot, global mouse movement or simulated typing is used. Password controls marked by Windows are skipped. Labels and titles may still contain sensitive text. Review the named target and action carefully. An edit replaces the full field. An invoked control can have effects outside the window, including opening another app. A dispatch message does not verify the result.

Each approval permits one action. The selection applies only to Private step. Preview and Live always use full-display capture. Custom-rendered and multi-process controls may be unavailable. Stop cancels a pending session but cannot undo an action already dispatched. The Windows helper requires 64-bit .NET Framework 4.x and Windows desktop speech recognition. Rebuild it after source changes with build-bridge.cmd.

## Windows checks

Run .win\Scripts\python.exe windows_smoke.py with Ollama running and gemma4:e2b installed. It creates two temporary forms, approves a test button in the first, checks editing, cancellation and stale selection, and tests two synthesized conversation turns. It does not record the microphone or capture the desktop. Run .win\SkyBridge.exe devices to check audio device initialization.

## Optional Groq vision with local fallback

In Vision model select groq:qwen/qwen3.8-27b. Start Talk, Preview or Live control. Enter a Groq Free Plan API key from https://console.groq.com/keys in the masked dialog. Skyfall keeps it in memory until exit. Alternatively, launch with GROQ_API_KEY already set in the process environment. A paid Groq account can be billed. The app does not enforce your account plan. Leave the key blank to switch back to Ollama.

Cloud requests can include full screenshots, text, conversation history and accessible labels. Hide sensitive information before consenting. Audio transcription stays local. Private step uses local Gemma when Groq is selected. Named control shortcuts can run without a model request.

Keep local Ollama running with gemma4:e2b available. If OpenRouter or Groq returns HTTP 429 during Talk, Skyfall uses Gemma locally for the requested wait time or initially 60 seconds. The next eligible request after that pause tries the cloud again. Previous commands are never replayed. Other cloud failures can switch the rest of the session to Gemma. A fallback does not retract data already sent to the cloud.

