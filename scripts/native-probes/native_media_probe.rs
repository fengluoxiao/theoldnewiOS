extern "C" {
    fn oldnewios_ci_imported_media() -> i32;
    fn oldnewios_ci_media_authorization() -> i32;
    fn oldnewios_ci_media_song_count() -> i64;
    fn oldnewios_ci_media_property_adapter() -> i32;
}
pub(crate) fn ci_verify_media(env: &mut Environment) {
    let imported=native_call(env,||unsafe{oldnewios_ci_imported_media()});
    assert_eq!(imported,0,"imported catalog/audio/transport stage {}",imported);
    log!("[CI-IMPORTED-MEDIA] real WAV query/filter/groups, owned file URLs, native playback time advancement, pause/skip and notifications passed");
    let saved = *env.cpu.regs();
    let cpsr = env.cpu.cpsr();
    let pool: id = msg_class![env;NSAutoreleasePool new];
    assert_eq!(unsafe { oldnewios_ci_media_property_adapter() }, 0);
    let library: id = msg_class![env;MPMediaLibrary defaultMediaLibrary];
    let same: id = msg_class![env;MPMediaLibrary defaultMediaLibrary];
    assert_eq!(library, same);
    let device: id = msg_class![env;MPMediaLibrary deviceMediaLibrary];
    assert_eq!(device, library);
    let status: i32 = msg_class![env;MPMediaLibrary authorizationStatus];
    assert_eq!(status, unsafe { oldnewios_ci_media_authorization() });
    let query: id = msg_class![env;MPMediaQuery songsQuery];
    let items: id = msg![env;query items];
    let native_count = unsafe { oldnewios_ci_media_song_count() };
    if native_count < 0 {
        assert_eq!(items, nil);
    } else {
        assert_ne!(items, nil);
        let count: u32 = msg![env;items count];
        assert_eq!(count as i64, native_count);
    }
    let system: id = msg_class![env;MPMusicPlayerController systemMusicPlayer];
    let legacy: id = msg_class![env;MPMusicPlayerController iPodMusicPlayer];
    let app: id = msg_class![env;MPMusicPlayerController applicationMusicPlayer];
    assert_ne!(system, nil);
    assert_eq!(system, legacy);
    assert_ne!(system, app);
    // Generated records are isolated ABI/data checks, not fabricated songs in
    // a native library or evidence of successful physical playback.
    let identifier = 0xfedc_ba98_7654_3210u64;
    let date = std::time::UNIX_EPOCH - std::time::Duration::from_secs(946_684_800);
    let record = Dictionary::from_iter([
        ("persistentID".to_owned(), Value::Integer(identifier.into())),
        ("title".to_owned(), Value::String("中文 title".into())),
        (
            "assetURL".to_owned(),
            Value::String("ipod-library://item/item.m4a?id=1".into()),
        ),
        ("releaseDate".to_owned(), Value::Date(date.into())),
        (
            "_artworkBounds".to_owned(),
            Value::Dictionary(Dictionary::from_iter([
                ("x".to_owned(), Value::Real(0.0)),
                ("y".to_owned(), Value::Real(0.0)),
                ("width".to_owned(), Value::Real(11.25)),
                ("height".to_owned(), Value::Real(18.5)),
            ])),
        ),
    ]);
    let item = entity(env, &record, "MPMediaItem");
    let got: u64 = msg![env;item persistentID];
    assert_eq!(got, identifier);
    let title: id = msg![env;item title];
    assert_eq!(ns_string::to_rust_string(env, title), "中文 title");
    let property = ns_string::get_static_str(env, "releaseDate");
    let original_date: id = msg![env;item valueForProperty:property];
    let unix: f64 = msg![env;original_date timeIntervalSince1970];
    assert!((unix + 946_684_800.0).abs() < 0.001);
    let serialized = property_list::serialize_plist(env, original_date);
    assert_eq!(serialized.as_date(), Some(date.into()));
    let property = ns_string::get_static_str(env, "assetURL");
    let url: id = msg![env;item valueForProperty:property];
    let url_class = env.objc.get_known_class("NSURL", &mut env.mem);
    let is_url: bool = msg![env;url isKindOfClass:url_class];
    assert!(is_url);
    let art: id = msg![env;item artwork];
    assert_ne!(art, nil);
    let bounds: CGRect = msg![env;art bounds];
    assert!((bounds.size.width - 11.25).abs() < 0.001);
    assert!((bounds.size.height - 18.5).abs() < 0.001);
    let number: id = msg_class![env;NSNumber numberWithUnsignedLongLong:identifier];
    let property = ns_string::get_static_str(env, "persistentID");
    let predicate: id = msg_class![env;MPMediaPropertyPredicate predicateWithValue:number forProperty:property comparisonType:0i32];
    () = msg![env;query addFilterPredicate:predicate];
    let copied: id = msg![env;predicate value];
    let roundtrip: u64 = msg![env;copied unsignedLongLongValue];
    assert_eq!(roundtrip, identifier);
    () = msg![env;query removeFilterPredicate:predicate];
    let array = ns_array::from_vec(env, vec![item]);
    let collection_id: id = msg_class![env;MPMediaItemCollection collectionWithItems:array];
    release(env, array);
    let first: id = msg![env;collection_id representativeItem];
    let got: u64 = msg![env;first persistentID];
    assert_eq!(got, identifier);
    let count: u32 = msg![env;collection_id count];
    assert_eq!(count, 1);
    let absent = collection(env, &Dictionary::new());
    let unavailable: id = msg![env;absent items];
    assert_eq!(unavailable, nil);
    release(env, absent);
    let empty = collection(
        env,
        &Dictionary::from_iter([("items".to_owned(), Value::Array(vec![]))]),
    );
    let available: id = msg![env;empty items];
    assert_ne!(available, nil);
    let empty_count: u32 = msg![env;available count];
    assert_eq!(empty_count, 0);
    release(env, empty);
    release(env, pool);
    env.cpu.regs_mut().copy_from_slice(&saved);
    env.cpu.set_cpsr(cpsr);
    eprintln!("[CI-NATIVE-MEDIA-TEST] native iOS27 library authorization/query oracle, player identity, ARM32 unsigned64 IDs, Unicode metadata, pre-2001 dates, URL/artwork/collection ownership passed; no physical playback claim");
}
