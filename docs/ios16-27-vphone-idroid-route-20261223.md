# iOS 17/27 preparation route compared with vphone and iDroid

The vphone route reaches a modern home screen by preparing a complete guest
bundle before QEMU starts. Its important boundary is:

1. select a matching Customer Erase build identity;
2. obtain the boot-chain inputs (UEFI/DarwinBoot, kernelcache, ADT and trust
   data) from the selected profile;
3. resolve AEA/WKMS metadata to a lawful FCS key and decrypt the OS volumes;
4. create the guest storage manifest and runtime variables;
5. start QEMU only after every referenced file and digest is present.

iDroid follows the same separation on Android: downloading an IPSW is only an
input acquisition phase, while the firmware preparation phase creates the
bootable directory. AEA is read through its metadata, the WKMS key URL and
wrapped response are resolved, then the decrypted DMG is handed to the APFS
and root-policy preparation code. Neither project treats an AEA byte stream as
a raw disk.

OldNewFirmware now follows the reusable parts of that boundary:

- IPSWRangeDownload.inc selects the single Customer Erase identity and
  persists each AEA member's com.apple.wkms.fcs-key-url and
  com.apple.wkms.fcs-response metadata beside the component receipt. The
  iPhone profiles also request the boot-chain members (iBoot/LLB/iBSS/iBEC,
  SEP/SPTM, restore ramdisk and trust data) instead of only the two disks.
- The receipt remains bootable=false until a verified AEA decrypt and the
  matching DarwinBoot/UEFI/ADT/trust/format-2 assembly have completed.
- ModernFirmwareBackend.inc rejects an AEA1 file before QEMU and gives the
  operator a precise preparation error. Both decrypted OS and SystemOS inputs
  are opened as DMG containers.

The catalog now has real iPhone targets for both ends of the requested range:
iPhone15,2 / iOS 17.7 (21H16) and iPhone17,3 / iOS 27.0.1 (24A446). The iOS 17
profile does not use AEA for its two volume members, but it still needs the
same boot-chain and format-2 assembly. The vphone-compatible iOS 27
route additionally pairs the guest with cloudOS 26.4 build 23E5207q, which
supplies the vresearch/vphone600 boot-chain and virtual SEP components; the
guest iOS IPSW alone is insufficient. iOS 27 therefore needs all of those
steps plus the WKMS/AEA key operation. A public CDN response, a downloaded
component receipt, or a successful xcode-27 compile is not guest boot evidence;
acceptance requires serial evidence through DarwinBoot/XNU and a responsive
SpringBoard.

The public packaging workflow is .github/workflows/firmware-public-package.yml.
It runs only on xcode-27, uploads the IPA and build receipts, and is
independent of the private game regression account.
