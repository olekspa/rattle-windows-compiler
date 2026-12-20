"""A representative upstream Rattle object file for the strict disk reader.

The CLI header, versions envelope, limits, and object dispatch follow
compiler/cli/src/{header,disk}.rt plus compiler/cli/header/src/lib.rt.
The checked blocks, index, and core footer follow
compiler/backend/object/src/file.rt and its Formats specs. The final
declared-import, page, listing-head, and listing-footer pieces follow
compiler/backend/object/src/stored/listing.rt and specs/Listing.antt.

The sample contains samplecrate::invoke (a function with a near relocation
to imported extern::foreign_probe) and samplecrate::ANSWER (constant 42).
Its item IDs use upstream ItemId FNV derivation. OFFSETS contains absolute
byte positions in SAMPLE; section ends are one-past-the-section.
"""

SAMPLE = bytes.fromhex(
    "726174746c652066303138393230363831643138646634206f626a6563740a"
    "1e00000000000000010b73616d706c656372617465080706050403020100"
    "15d4d4c13d4fd8d280000000def405dec1872bc5010074e98dee5e7a1123"
    "06696e766f6b6509000000666e28292d3e7533320006000000e800000000"
    "c301010000000000921ae335b688958f3bc54ef821d3a23f01019e14760c"
    "685b433a06414e5357455203000000753332010104000000000000002a"
    "00000000000000000000000004000000000000004ce19df473928b590100"
    "921ae335b688958f0d666f726569676e5f70726f62650000000010000000"
    "40000000000000003f00000000000000100000003bc54ef821d3a23f4ce1"
    "9df473928b59ce553820660852234c00000038aac2b478a312d800921ae3"
    "35b688958f0d666f726569676e5f70726f62650000000004000000000000"
    "00000000000000000040000000000000003bc54ef821d3a23f921ae335"
    "b688958f030000000000000040000000000000003f000000000000004ce1"
    "9df473928b591000000074e98dee5e7a11239e14760c685b433a08000000"
    "000000000200000010000000000000000100000005000000020000001000"
    "00000b6ec7406c9e9f6fb97f434a30c6079b100000000900000000000000"
    "348526cc0c94be960000000100921ae335b688958ffcab56d364120708"
    "000000001b000000d7000000000000001b000000220f85d5d836d8fd8d"
    "000000920795cc5e363716f0000000427e6b5ba8f1f1d4"
)

# All values are absolute offsets (byte positions), not offsets within sections.
# Byte ranges begin at these positions; end_* entries mark their exclusive end.
OFFSETS = {
    "header": 0,
    "compiler_stamp": 7,
    "kind": 24,
    "header_end": 31,
    "versions_length": 31,
    "versions": 39,
    "versions_checksum": 61,
    "versions_end": 69,
    "limits": 69,
    "limits_checksum": 73,
    "limits_end": 81,
    "object_core": 81,
    "function_block": 81,
    "function_definition_count": 81,
    "function_symbol_tag": 82,
    "function_item_id": 83,
    "function_name_length": 91,
    "function_name": 92,
    "function_interface_length": 98,
    "function_interface": 102,
    "function_contents_tag": 111,
    "function_code_length": 112,
    "function_code": 116,
    "function_relocation_count": 122,
    "function_relocation_offset": 123,
    "function_relocation_field": 127,
    "relocation_target_symbol_tag": 128,
    "relocation_target_item_id": 129,
    "function_block_checksum": 137,
    "function_block_end": 145,
    "static_block": 145,
    "static_definition_count": 145,
    "static_symbol_tag": 146,
    "static_item_id": 147,
    "static_name_length": 155,
    "static_name": 156,
    "static_interface_length": 162,
    "static_interface": 166,
    "static_contents_tag": 169,
    "static_rope_run_count": 170,
    "static_rope_bytes_length": 171,
    "static_rope_bytes": 179,
    "static_rope_zero_suffix": 183,
    "static_pointer_count": 191,
    "static_alignment": 192,
    "static_block_checksum": 200,
    "static_block_end": 208,
    "object_index": 208,
    "index_import_count": 208,
    "index_import_symbol_tag": 209,
    "index_import_item_id": 210,
    "index_import_name_length": 218,
    "index_import_name": 219,
    "index_import_interface_length": 232,
    "index_lengths_words_length": 236,
    "index_lengths_words": 240,
    "index_checksums_bytes_length": 256,
    "index_checksums_bytes": 260,
    "index_checksum": 276,
    "object_index_end": 284,
    "object_index_length": 284,
    "object_footer_checksum": 288,
    "object_core_end": 296,
    "listing_declared_import": 296,
    "listing_import_symbol_tag": 296,
    "listing_import_item_id": 297,
    "listing_import_name_length": 305,
    "listing_import_name": 306,
    "listing_import_interface_length": 319,
    "listing_declared_end": 323,
    "listing_pages": 323,
    "listing_page_table_length": 467,
    "listing_page_table_words": 471,
    "listing_page_checksum": 479,
    "listing_first_page_record": 323,
    "listing_second_page_record": 363,
    "listing_pages_end": 395,
    "listing_head": 395,
    "listing_head_checksum": 528,
    "listing_head_end": 536,
    "listing_footer": 536,
    "listing_footer_head_length": 536,
    "listing_footer_head_length_checksum": 540,
    "listing_footer_whole_length": 548,
    "listing_footer_whole_length_checksum": 552,
    "sample_end": 560,
}