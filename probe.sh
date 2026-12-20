set -eu
lib=~/rattle-overnight/matched/bazel-bin/external/rattle+/library
~/bob-rattle/rattle/build/rattle build --unproved -O3 --crate-name probe --output probe.elf --library-crates core,os,access,heap,global,alloc,std $(for c in core os access heap global alloc std; do echo "$c=$lib/$c/$c.rti"; done) probe=probe.rt,core,std
nm -S probe.elf | grep probe::
objdump -d --disassemble=probe::blend probe.elf