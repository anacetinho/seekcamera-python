# Third-party notices

## libusb 1.0.30

The bundled files `native/arm64/libusb-1.0.dll` and `native/x64/libusb-1.0.dll`
are the official windows binaries from libusb 1.0.30
(<https://github.com/libusb/libusb/releases/tag/v1.0.30>).

libusb is licensed under the GNU Lesser General Public License, version 2.1 or
later. See `native/LIBUSB_COPYING.txt` for the full license text.

## libseek-thermal

The Seek Compact USB protocol and frame layout used by `seekthermal_app` were
implemented with reference to the open-source libseek-thermal project:

<https://github.com/OpenThermal/libseek-thermal>

Copyright (c) 2017 Eavise Research Group

Permission is hereby granted, free of charge, to any person obtaining a copy of
this software and associated documentation files (the "Software"), to deal in
the Software without restriction, including without limitation the rights to
use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies
of the Software, and to permit persons to whom the Software is furnished to do
so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.

## Microsoft WinUSB

The app does not redistribute any part of the Seek Thermal SDK. On Windows the
camera is expected to use Microsoft's inbox WinUSB driver (`winusb.sys`).
