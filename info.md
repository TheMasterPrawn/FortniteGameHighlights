On windows with fortnite it can auto record eliminations etc. fortnite has come to linux , and runs very well with easy anti cheat v2. Ive been playing on it for a while. I miss this integration though on Linux. 


The particularly interesting part is that NVIDIA doesn't need to visually recognise an elimination, a double elimination or a Victory Royale on the screen. Fortnite has a native integration with NVIDIA's Highlights SDK, which allows the game itself to tell the recording software when a significant event has occurred.

This is fundamentally different from NVIDIA Instant Replay, where you manually trigger the saving of a recording.



Given your recent interest in sourcing Fortnite elimination and victory screenshots, this could be particularly relevant if you're investigating building your own automatic clip-recording solution, potentially under Linux.
1. Technical presentations and documentation
I've found some particularly useful original NVIDIA developer resources, including actual GDC presentations.


GDC 2018 – Capture Amazing Content with NVIDIA Ansel and Highlights

Presented by Bryan Dudash from NVIDIA. Covers the integration of developer-defined gameplay events with automatic video recording.
Watch the GDC presentation



GDC 2017 – Adding Game Video and Screenshot Highlights

More low-level technical information, including API calls, timestamps and the recording buffer.
Read the presentation slides



Implementing NVIDIA Highlights Plugin for Unreal Engine 4

Probably the most useful resource for your purposes. Includes C++ interfaces, event stacks, debugging, and a real-world implementation in PUBG.
Read the technical article



NVIDIA Highlights SDK

Official SDK, source access and integration documentation. NVIDIA now classifies this as a legacy, unsupported SDK, although it remains available.

In planning mode, is it possible to read the api calls on NVidia on Linux ? Is it locked to NVidia cards only. 

On Nvidia on Linux none of the recording functionality exists and the NVidia overlay id not ported over. I would like this to work on NVidia and AMD , as AMD is my preffered card on Linux. Tell me how you would like to explore this , creating using something like GSR screen recorder, but answer calls from NVidias implementation. Note, nothinn can mess with secureboot, signing keys etc on the device as this will break fortnites easy anti cheat implmentation on linux. 