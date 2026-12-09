# Nokia E72 — Transparent Home Screen Bars (ROMPatcher+)

A surgical **2-byte ROMPatcher+ (.rmp) patch** for the **Nokia E72** (Symbian OS 9.3 / S60 3rd Edition Feature Pack 2, 320×240 QVGA landscape) that makes the top **Status Pane** and bottom **Softkey / Control Pane** completely transparent on the Home Screen whenever a custom wallpaper is set.

Tested and verified on real Nokia E72 hardware.

---

## Problem

On the Nokia E72 (S60v3 FP2), custom wallpapers are not cropped—the wallpaper layer is already rendered full-screen (`320×240`) across the top, middle, and bottom panes. However, Symbian composites two horizontal theme bar overlays over the top Status Pane and bottom Control Pane, obscuring the upper and lower strips of the wallpaper.

---

## Root Cause & Reverse Engineering

Cross-referencing `eikcoctl.dll`, `aknskins.dll`, `aknskinsrv.dll`, `avkon.dll`, and the ROM `.skn` skin definitions reveals how S60v3 FP2 draws the Home Screen bars:

1. **Pane Context Setup (`eikcoctl.dll`)**
   - Both `CEikStatusPane::SetupSkinContext` (across all Idle status pane layouts: `R_AVKON_STATUS_PANE_LAYOUT_IDLE_FLAT` `0x08cc018e`, `IDLE` `0x08cc0032`, `STACON_IDLE` `0x08cc0185`/`0x08cc0186`, and `IDLE_EXTENDED` `0x08cc01b2`) and `CEikCba` (bottom softkey bar when `AknStatuspaneUtils::IdleLayoutActive()` is true) instantiate `CAknsMaskedLayerBackgroundControlContext` (`aknskins@189`, context type `EAknsControlContextTypeMaskedLayered = 6`).
   - **Layer 0** is assigned `KAknsIIDWallpaper` (`0x10005a26:0x1180`), covering the full `320×240` screen rectangle.
   - **Layers 1..N** are assigned the theme's bar graphics (`QsnBgScreenIdle` `0x1001`, `QsnFrStatusFlat` `0x2160..0x2169`, `QsnBgAreaStatusIdle` `0x1011`, `QsnBgAreaControlIdle` `0x1022`, `QsnBgAreaStacon*Idle` `0x1034..0x1037`).
   - `CAknsMaskedLayerBackgroundControlContext::SetLayerMaskAndSizeL` (`aknskins@188`) renders Layers `1..N` into an off-screen bitmap (`iOffScreenBitmap` at `[context, #0x1c]`) and loads the Idle alpha mask (`0x101f86e3:0x19cb..0x19ce`)—**only** when a custom wallpaper (`Layer 0`) exists and the mask item ID is not `KAknsIIDDefault`.

2. **Drawing Pipeline (`AknsDrawUtils::Background`, `aknskins.dll` ordinal `@6`)**
   - First, `AknsDrawUtils::Background` draws **Layer 0** (the user's full-screen custom wallpaper) directly onto the window graphics context.
   - Next, it checks whether the control context is `EAknsControlContextTypeMaskedLayered` (`type == 6`) and whether `iOffScreenBitmap` (`[r6, #0x1c]`) is non-NULL.
   - If non-NULL, it alpha-blends `iOffScreenBitmap` (the top/bottom theme bars) over the wallpaper before restoring the graphics context and returning `ETrue`.

3. **The 2-Byte Surgical Patch**
   - Across the entire UI stack (`aknskins.dll`, `eikcoctl.dll`, `avkon.dll`, `EikCore.dll`, `aknskinsrv.dll`), `CAknsMaskedLayerBackgroundControlContext` with a non-NULL `iOffScreenBitmap` is **exclusively** active on the Home Screen Status Pane and Home Screen Softkey Bar when a custom wallpaper is set.
   - Replacing `movs r7, #0` (`00 27`) at `0x81e2b2e2` (file offset `0x0019c2` in `aknskins.dll`) with an unconditional Thumb branch `b 0x81e2b366` (`40 E0`) skips blitting the masked bar overlay and jumps directly to the standard GC pen/brush cleanup and `return ETrue` epilogue.

### Disassembly (`sys\bin\aknskins.dll`)

```armasm
; Inside AknsDrawUtils::Background (aknskins@6)
; Layer 0 (custom fullscreen wallpaper) has already been drawn above.

0x81e2b2dc (0x0019bc): f069      ldr     r0, [r6, #0x1c]   ; r0 = iOffScreenBitmap
0x81e2b2de (0x0019be): 0028      cmp     r0, #0x0          ; NULL in menus/apps or when no wallpaper is set
0x81e2b2e0 (0x0019c0): 59d0      beq     0x81e2b396        ; take normal unmasked layer loop if NULL

; --- BEFORE ---
0x81e2b2e2 (0x0019c2): 0027      movs    r7, #0x0          ; begin blitting masked bar overlay...

; --- AFTER ---
0x81e2b2e2 (0x0019c2): 40e0      b       0x81e2b366        ; skip overlay -> restore GC state & return ETrue
```

---

## Features & Safety

- **Theme-independent:** Works across all built-in Nokia themes and third-party `.sis` / `.sisx` themes whenever a custom wallpaper is selected.
- **Zero side effects outside Home Screen:** Menus, applications, dialogs, and Settings continue drawing their normal Status Pane and Softkey bars (`iOffScreenBitmap == NULL`).
- **Graceful fallback without wallpaper:** If you switch back to the theme's default background (no custom wallpaper), `iOffScreenBitmap` remains `NULL` and the theme renders normally without blank/black bars.
- **Position-independent `SnR:` patch:** Uses ROMPatcher+'s `SnR:` (Search & Replace) directive with a verified unique 14-byte pattern. If applied on an incompatible firmware build where the pattern differs, ROMPatcher+ safely refuses to apply (red cross) rather than corrupting memory.

---

## Patch Content

File: [`patches/TransparentIdleBars_E72.rmp`](patches/TransparentIdleBars_E72.rmp)

```ini
; TransparentIdleBars_E72.rmp
; Nokia E72 (Symbian OS 9.3 / S60v3 FP2, 320x240) - Transparent Top & Bottom Home Screen Bars
; Skips drawing masked theme bar overlays on top of a custom fullscreen wallpaper
; in AknsDrawUtils::Background (sys\bin\aknskins.dll @ VA 0x81e2b2e2 / offset 0x0019c2).
; Safe: menus, apps, and default theme backgrounds (when no wallpaper is set) remain unchanged.
SnR:sys\bin\aknskins.dll:F069002859D00027079706F0D0EE:F069002859D040E0079706F0D0EE
```

---

## Installation

### Prerequisites
- A hacked/unlocked **Nokia E72** (or compatible S60v3 FP2 device) with **ROMPatcher+** installed (`patcher.ldd` / `patcherShadow.ldd`).

### Steps
1. Copy [`TransparentIdleBars_E72.rmp`](patches/TransparentIdleBars_E72.rmp) to `E:\Patches\` on your **microSD memory card**.
   > **Safety tip:** Storing experimental patches on `E:\Patches\` instead of `C:\Patches\` ensures that if anything ever goes wrong at boot, simply removing the microSD card bypasses auto-patches cleanly.
2. Open **ROMPatcher+**, select **`TransparentIdleBars_E72`**, and choose **Apply** (the icon turns green).
3. Return to the Home Screen (or enter Menu and exit back to the Home Screen) while a custom wallpaper is set—both the top and bottom horizontal bars will immediately become transparent.
4. Once confirmed working, open **ROMPatcher+ → Options → Add to Auto** so the patch persists across reboots.

---

## Verifying or Rebuilding Against Your Own ROM Dump

If you dumped `Z:\sys\bin\aknskins.dll` from your Nokia E72 (or another S60v3 FP2 device) using X-plore, you can verify binary compatibility and regenerate the `.rmp` file using the included Python 3 script (no external dependencies required):

```bash
python tools/verify_and_build_patch.py path/to/aknskins.dll
```

The script validates the Symbian XIP `TRomImageHeader`, verifies that the 14-byte target sequence appears **exactly once**, computes the exact branch offset to the GC cleanup epilogue, prints a before/after Thumb-1 disassembly, and writes the `.rmp` file with CRLF line endings.

---

## Repository Structure

```text
.
├── patches/
│   └── TransparentIdleBars_E72.rmp   # Ready-to-use ROMPatcher+ patch
├── tools/
│   └── verify_and_build_patch.py     # Standalone ROM analyzer & .rmp generator
├── .gitignore
├── LICENSE
└── README.md
```

*(Note: No copyrighted Nokia/Symbian ROM binaries or `.skn` files are distributed in this repository.)*

---

## License

Released under the [MIT License](LICENSE).
