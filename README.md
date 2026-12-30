# DeskRelay

Use the keyboard, microphone and trackpad of a nearby Mac on an Ubuntu PC. Keep the PC’s monitor, mouse and keyboard in use. DeskRelay has no screen capture, clipboard sync or cloud relay.

DeskRelay runs as a menu bar app on the Mac and a desktop receiver on Ubuntu. Both computers can stay in use while you switch keyboard, microphone and pointer sharing independently or together. Ubuntu can also send its stereo output to the Mac.

## Requirements

| Device | Requirements |
| --- | --- |
| Mac sender | Apple silicon, macOS 13 or later, a usable audio input for mic sharing |
| Ubuntu receiver | Ubuntu 24.04 with a logged-in GNOME desktop, the GNOME remote desktop portal, and PipeWire with PulseAudio compatibility or PulseAudio |
| Network | A trusted local network where the Mac can reach the Ubuntu PC over IPv4 and TCP port 48521 |

Intel Macs, other desktop environments, login screens and internet access are outside the supported setup for this preview.

## Downloads

Open **Releases** on this repository and select **v0.3.0**. Use a matching sender and receiver. Download `SHA256SUMS` alongside both installers to verify them from their download folder.

| Device | File |
| --- | --- |
| Mac | `DeskRelay-Mac-0.3.0-arm64.zip` |
| Ubuntu | `deskrelay-ubuntu_0.3.0_all.deb` |

On macOS run `shasum -a 256 -c SHA256SUMS`. On Ubuntu run `sha256sum -c SHA256SUMS`. Each downloaded installer should report `OK`. If you downloaded just one installer, compare its hash with the corresponding line in `SHA256SUMS`.

When upgrading, quit both apps before updating the receiver and replacing the Mac app. Pairing is preserved. macOS may ask you to grant permissions to the updated build.

## Get connected

1. On Ubuntu, open the release and download **deskrelay-ubuntu_0.3.0_all.deb**. In a terminal, run

   ```bash
   cd ~/Downloads
   sudo apt install ./deskrelay-ubuntu_0.3.0_all.deb
   ```

   Launch **DeskRelay** from the Ubuntu app grid as your normal user. Approve the desktop’s keyboard and pointer request. The system may call this remote desktop access. Keep the window open or minimized. It displays the PC's IP address. If there are several, choose the one on the same network as the Mac.

2. On the Mac, unzip **DeskRelay-Mac-0.3.0-arm64.zip** and drag **DeskRelay.app** into Applications before granting permissions. The app is ad-hoc signed and has no Apple notarization. If macOS blocks the download, verify the checksum and source before deciding whether to use **System Settings → Privacy & Security → Open Anyway**. A build from source is also available below.

3. Open the Mac app, allow Local Network access if prompted, enter the IP address and click **Connect**. On the first connection, compare all four groups of the code on both displays. Click **Codes match** on both only if they match. Reject unexpected requests. All switches start off on a manual connection.

4. Use the switches or shortcuts. On first use, allow macOS Accessibility for keyboard and pointer routing and Microphone for audio. On newer macOS versions, Accessibility permission may appear under **Privacy & Security → Device Control and Data Access**. If prompted to quit and reopen after a permission change, reconnect. The app lives in the menu bar. Closing the Mac panel hides it and keeps the current switches active.

| Control | Effect |
| --- | --- |
| **F9** | **Switch keyboard, microphone, trackpad and Ubuntu audio together. Press again to stop sharing.** |
| F6 | Direct keyboard input to Ubuntu or back to the Mac |
| F7 | Start or stop sending the Mac’s default microphone |
| F8 | Switch pointer movement, clicks, dragging and scrolling |
| Control + Option + Esc | Disconnect immediately while keyboard sharing is on |
| Ubuntu audio switch | Route Ubuntu sound to the Mac independently |
| Disconnect or Quit | Stop sharing all devices |
| Stop and quit on Ubuntu | Stop listening and remove the temporary audio devices |

Hold **Fn** with F6–F9 if needed. F8 must be free so you can always return the pointer. Switching F6 alone leaves the other two devices unchanged. The menu bar shows **Mac** or **PC** for the keyboard, **↗** for the pointer and **● MIC** while sending audio.

**Trackpad scope** — While shared, macOS pointer events from all connected mice and trackpads go to Ubuntu. Movement, primary and secondary clicks, dragging and two-finger scrolling are supported. System gestures such as desktop switching and pinch-to-zoom are outside this version. The Mac panel hides while the pointer is shared. Use F8 to bring the pointer back, or stop DeskRelay on the PC using the PC's own mouse.

## Listen through the Mac

Pair your headphones to the Mac and select them under **System Settings → Sound → Output**. Select the MacBook microphone under **Input** if you want stereo Bluetooth playback while speaking. Press F9 or enable **Ubuntu audio** in the DeskRelay panel. Ubuntu sends stereo audio to the Mac through a temporary output called **DeskRelay to Mac**. If an application uses an explicitly selected output, choose this output in the application. DeskRelay restores the previous Ubuntu output when sharing ends unless you selected a different output.

Audio uses small buffers with a bounded playback queue. The end-to-end delay also includes the operating systems, Wi-Fi and Bluetooth. The network RTT display measures the connection round trip only.

## Reconnect after sleep

Keep DeskRelay open on both computers. The Mac retries with the existing pairing when Ubuntu sleeps or the network drops, and resumes the previously shared devices when Ubuntu is reachable again. If the Mac locks or sleeps, it reconnects after wake and unlock with sharing off. **Disconnect**, **Cancel**, or quitting stops retries. A changed Ubuntu IP address requires entering the new address.

If GNOME closes the Ubuntu input session, DeskRelay tries to restore the session when the desktop portal provides a restore token. Ubuntu may require input approval again. Use **Restore input access** in the Ubuntu receiver if needed. The Mac reconnects when the receiver is ready.

## Start dictation

1. Turn on F7 or F9 before opening the app’s dictation control. Speak and watch the two meters inside the Ubuntu DeskRelay window. **From Mac** shows arriving audio. **Ubuntu input** reads the virtual mic through an independent recording stream. No recording is saved.
2. If both meters move and dictation stays blank, start listening in Codex or Claude. While it is listening, click **Choose listening app…** in DeskRelay and pick the matching recording stream. Only streams visible to the PulseAudio interface are listed. An app may expose a browser or helper process instead of its own name. If unsure, use its own microphone selector.
3. If only the first meter moves, check that Ubuntu has **DeskRelay_Mic** selected. To try the alternate route, close the receiver, then run `DESKRELAY_COMPAT_AUDIO=1 /usr/bin/python3 -I /usr/lib/deskrelay/launch.py` in the Ubuntu desktop terminal. Reconnect and start dictation again.

While sharing, the receiver sets DeskRelay_Mic as the default input, unmutes that virtual source and sets its gain to 100%. It attempts to restore the previous default when sharing stops, unless you selected a different input in the meantime. Other recording apps following the default input may also receive sound. Stop dictation before turning off sharing if your PC has another live mic. PipeWire uses a direct pipe when available. PulseAudio and compatibility mode use a temporary DeskRelay_Bus output. Leave your usual speakers selected.

## Check the first session

- Open a blank editor on Ubuntu with the PC mouse. Release modifier keys, press F6 on the Mac, and type a few words. Press F6 again and check a Mac editor. Physical key positions follow Ubuntu’s layout. Command maps to Super, Option to Alt and Control to Ctrl. Special media keys and some system shortcuts may stay on macOS. The switch applies to keyboards attached to the Mac.
- Press F8 and try a two-finger scroll and a click in the Ubuntu editor. Press F8 again to return the pointer. Check F9 twice to verify the four controls switch on and off.
- Open Codex or Claude on Ubuntu and use that app’s own dictation feature if it offers one. F7 shares sound. It does not turn on dictation in other apps. Use the mic only when needed. Other apps with microphone access on Ubuntu can consume the stream, and voice services may send audio off-device.
- Check the Mac's **RTT** number while typing. It measures network round-trip time, separate from microphone buffering, input processing and transcription. An Ethernet connection for the PC and strong Wi-Fi on the Mac can help. A network interruption can cause delayed or dropped input. Avoid typing secrets during testing or when uncertain about the destination.

## Troubleshooting

- **Connection fails** — Use the current Ubuntu address and a trusted LAN. Allow local network access on the Mac. Check whether your router isolates clients or a firewall blocks TCP 48521. Keep that port private. Do not forward it from the internet.
- **macOS shows a permission prompt even though DeskRelay is enabled** — Quit all DeskRelay copies. Remove the old DeskRelay entry from Accessibility or Device Control and Data Access. Add the exact updated app you intend to launch and reopen it. Ad hoc signing can cause macOS to treat each build as a different app for permission checks.
- **Switching fails** — Check Accessibility, leave secure text fields and retry. Use F8 to return the pointer, then click Disconnect. You can also stop the Ubuntu receiver. Closing the connection releases held keys. A heartbeat checks the connection roughly every 400 ms. An unresponsive link normally stops in about two seconds.
- **No microphone** — Check the default input on the Mac, the Ubuntu sound settings and the app's own permissions. If the audio server restarts, restart the receiver. To inspect devices use `pactl list short sources`. For startup errors run `/usr/bin/python3 -I /usr/lib/deskrelay/launch.py` in the Ubuntu desktop terminal. If the receiver was forcibly killed and left stale audio modules, sign out and back in before retrying.
- **Pairing reset** — Disconnect on the Mac, choose **Forget PC**, then **Forget Mac** on Ubuntu. Restart the receiver. This also handles a partial pairing or a replaced PC certificate.

## Local data and design

The receiver listens on TCP 48521 and limits clients to private addresses. The first connection uses TLS 1.3 with a self-signed receiver certificate and a comparison code derived from the certificate and a random client nonce. After approval the Mac pins the certificate and stores a random credential in its user-only application support directory. Ubuntu stores the credential hash and certificate files under `~/.config/deskrelay` or the XDG config directory. The last PC address is a Mac app preference. Treat these files as sensitive.

DeskRelay does not save typed text or audio. The Mac installs the active keyboard filter only while routing to the PC. It requests 10 ms audio buffers and sends 48 kHz mono signed 16-bit PCM, about 0.77 Mbit/s before network overhead. Ubuntu playback sends 48 kHz stereo 16-bit PCM, about 1.54 Mbit/s before overhead. A single TLS connection uses TCP_NODELAY and bounded sender queues. Audio frames can be dropped under load. TCP loss can delay subsequent packets. No remote login, background service, sudo input helper or always-on microphone is installed.

## Source layout

| Path | Role |
| --- | --- |
| `mac/` | Swift menu bar app, input capture, microphone capture and encrypted connection |
| `ubuntu/` | Python and GTK receiver, GNOME input forwarding and virtual microphone |
| `scripts/` | Local build, packaging and test commands |
| `tests/` | Startup, transport and synthetic audio checks |

## Build and test

On an Apple silicon Mac with Swift 5.8+ command line tools, Python 3.10+, OpenSSL and XZ support for Python, run from this repository

```bash
./scripts/build.sh
./scripts/test.sh
(cd build && shasum -a 256 -c SHA256SUMS)
```

The build creates the Mac app, a zip, a Debian package and checksums in `build/`. Use a clean checkout when building. The tests use temporary identities, loopback TCP and synthetic data. They cover approval, invalid credentials, reconnect, malformed packets, channel gating, key release, audio failure and Swift/Python interoperability. The desktop devices are simulated. For an isolated PulseAudio test with no physical inputs, run `python3 tests/test_sound_server.py` on a machine with pulseaudio and pulseaudio-utils. It creates a private server and verifies recording from a synthetic source. Verify the actual permissions, keyboard routing, microphone levels and network delay on the target computers.

To check the receiver window on a graphical desktop with GTK 3 and 4 installed, run `/usr/bin/python3 tests/test_startup.py`. Each case starts a fresh process and stops before requesting keyboard access.

## Uninstall

To remove DeskRelay, forget the pairing on both sides and quit. Delete the Mac app and run `sudo apt remove deskrelay` on Ubuntu. User preferences and the Ubuntu identity directory survive removal.

## License

DeskRelay is available under the [MIT License](LICENSE).
