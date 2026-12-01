# GUI executable icon

## What was done

- Added `client/res/sangtachi.ico` and `client/res/sangtachi_gui.rc`. The `.rc` puts the icon in as `IDI_ICON1`. On Windows Qt also uses the resource of this name as the window icon
- Added the `.rc` to the `sangtachi_gui` sources in `client/CMakeLists.txt`. The console executable does not get it
- Added an icon paragraph under the GUI executable part of `architecture.md` 3.5

## Decisions

- The picture the owner chose is the handwritten signature "Mere" from the owner's blog (`C:\me\Blog\Blog\assets\images\profile_photo.png`, 400×400, transparent background). The owner chose it knowing it is not a Sangtachi picture
- The blog's `favicon.ico` holds only one 16×16 image, so it was not used. Sizes 16, 24, 32, 48, 64 and 256 px were made from the PNG
- Black strokes on a transparent background vanish on a dark taskbar. A white rounded square goes behind them
- At 32 px and below the strokes disappear, so they were thickened. At 16 px the letters cannot be read. This was accepted
- The window holds no picture. No Qt image plugin (`imageformats`, `iconengines`) is needed, so `package-gui.ps1` and the distributable stay the same
- The icon was made once with Pillow. The generating script is not kept in the repo

## Verification

- A GUI Release build in a temporary folder outside the repo (Qt 6.12.0 msvc2022_64). The RC step ran, and the associated icon extracted from the executable was this picture
- The GUI window was not opened to look at the window icon
- The default run of `scripts/test.ps1` passed
- Document gate `VERDICT: pass`

## Review

- Cross-model review (GPT-6.1 Sol, staged diff): `LGTM - no blockers`. The lenses were correctness, security, robustness, build wiring (CMake, the `.rc` path, the Qt window icon, Linux builds), and docs matching the code
