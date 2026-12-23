# Shared QEMU ARM/AArch64 configuration for the modern iOS system target.
# Keep the Linux/Windows reference board in the same device closure, but do
# not enable the broad PCI catch-all or a guest GPU backend that is not wired
# to the iOS host yet.
CONFIG_ARM_VIRT=y
CONFIG_SBSA_REF=y
CONFIG_VRESEARCH101=y
CONFIG_VIRTIO_PCI=y
CONFIG_VIRTIO_BLK=y
CONFIG_VIRTIO_INPUT=y
CONFIG_USB_XHCI_PCI=y
CONFIG_USB_HID=y
