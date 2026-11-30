# sourced by the session and the greeter: real GPU or software rendering?
# (virtio-gpu without 3D still exposes a render node, so ask the driver)
if ! ls /dev/dri/renderD* >/dev/null 2>&1 || timeout 5 eglinfo.x86_64-linux-gnu -B -p gbm 2>/dev/null | grep -qi 'renderer.*\(llvmpipe\|softpipe\|swrast\)'; then
  export MODUS_SOFTWARE=1 GSK_RENDERER=cairo WLR_NO_HARDWARE_CURSORS=1 WLR_RENDERER_ALLOW_SOFTWARE=1
  export LP_NUM_THREADS=0        # finish each frame before it is shown, so nothing tears
else
  export GSK_RENDERER=ngl
fi
export GTK_A11Y=none
