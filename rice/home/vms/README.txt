VIRTUAL MACHINES
================

This is where QEMU looks for things to boot. The menu entry "QEMU", and the
command athenadria-qemu, read these folders and offer what they find.

    ~/vms/iso/      Installer and live media. Put downloaded .iso files here.
                    An ISO is offered with a CD drive and booted from it.

    ~/vms/disks/    The virtual hard disks machines actually run on - .qcow2,
                    .img, .raw, .vmdk, .vdi, .qed.

    ~/vms/          Loose images directly here are found too. The subfolders
                    exist because an installer and a running machine's disk
                    are different things, not because the split is enforced.

~/Downloads is also searched, last, so an ISO works the moment it finishes
downloading. Moving it to iso/ afterwards is tidier but nothing breaks if you
do not.

These folders are searched one level deep, not walked. A sub-subfolder of your
own making will not be seen.


MAKING A NEW DISK
-----------------

    qemu-img create -f qcow2 ~/vms/disks/name.qcow2 40G

Then boot the installer ISO and the new disk together:

    athenadria-qemu -- -cdrom ~/vms/iso/thing.iso -boot d \
                       -drive file=~/vms/disks/name.qcow2,if=virtio \
                       -m 4096 -enable-kvm -cpu host -display gtk

Anything after -- goes straight to qemu-system-x86_64, so the launcher stays
out of the way when you know what you want.


WHAT THE LAUNCHER CHOOSES FOR YOU
---------------------------------

Picked from the menu, a machine gets KVM, the host CPU model, half this
machine's RAM, up to 4 cores, virtio disk and network, the GTK display and
PulseAudio-backed Intel HDA. If /dev/kvm is not usable by your account it
says so and why, rather than silently running at a crawl.
