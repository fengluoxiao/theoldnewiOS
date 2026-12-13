// Real imported audio through guest queries, VFS and the shared private player.
pub(crate) fn ci_verify_imported_guest(env: &mut Environment) {
    let saved=*env.cpu.regs();let cpsr=env.cpu.cpsr();
    let pool:id=msg_class![env;NSAutoreleasePool new];
    let query:id=msg_class![env;MPMediaQuery songsQuery];
    let items:id=msg![env;query items];let count:u32=msg![env;items count];
    assert_eq!(count,1,"production importer must publish exactly one fixture");
    let library:id=msg_class![env;MPMediaLibrary defaultMediaLibrary];
    let has:bool=msg![env;library hasMedia];assert!(has);
    let has:bool=msg![env;library hasSongs];assert!(has);
    let has:bool=msg![env;library hasMediaOfType:1u32];assert!(has);
    let has:bool=msg![env;library hasMediaOfType:0x100u32];assert!(!has);
    let has:bool=msg![env;library hasPlaylists];assert!(!has);
    let has:bool=msg![env;query _hasItems];assert!(has);
    let count:u32=msg![env;query _countOfItems];assert_eq!(count,1);
    let copied:id=msg![env;query copy];assert_ne!(copied,query);
    let property=ns_string::get_static_str(env,"persistentID");
    let absent:id=msg_class![env;NSNumber numberWithUnsignedLongLong:7u64];
    let filter:id=msg_class![env;MPMediaPropertyPredicate predicateWithValue:absent forProperty:property];
    ()=msg![env;copied setFilterPropertyPredicate:filter];
    let found:id=msg![env;copied predicateForProperty:property];assert_eq!(found,filter);
    let count:u32=msg![env;copied _countOfItems];assert_eq!(count,0);
    let count:u32=msg![env;query _countOfItems];assert_eq!(count,1,"copy must have independent filters");
    let set:id=msg![env;copied filterPredicates];
    let rebuilt:id=msg_class![env;MPMediaQuery alloc];
    let rebuilt:id=msg![env;rebuilt initWithFilterPredicates:set];
    let has:bool=msg![env;rebuilt _hasItems];assert!(!has);
    ()=msg![env;rebuilt setFilterPredicates:set];
    ()=msg![env;rebuilt removePredicatesForProperty:property];
    let has:bool=msg![env;rebuilt _hasCollections];assert!(has);
    let count:u32=msg![env;rebuilt _countOfCollections];assert_eq!(count,1);
    let info:id=msg![env;rebuilt collectionSectionInfo];
    let count:u32=msg![env;info count];assert_eq!(count,1);
    let rows:id=msg![env;info sections];
    let count:u32=msg![env;rows count];assert_eq!(count,1);
    release(env,rebuilt);release(env,copied);
    let sections:id=msg![env;query itemSections];
    let first_section:id=msg![env;sections objectAtIndex:0u32];
    let range:NSRange=msg![env;first_section range];
    assert_eq!((range.location,range.length),(0,1));
    let first:id=msg![env;items objectAtIndex:0u32];
    let identifier:u64=msg![env;first persistentID];
    let title:id=msg![env;first title];
    assert_eq!(ns_string::to_rust_string(env,title),"Local Audio Test");
    let title_key=ns_string::get_static_str(env,"title");
    let keys:id=msg_class![env;NSSet setWithObject:title_key];
    let values:id=msg![env;first valuesForProperties:keys];
    let bulk_title:id=msg![env;values objectForKey:title_key];
    let same:bool=msg![env;bulk_title isEqualToString:title];assert!(same);
    let url:id=msg![env;first assetURL];let path:id=msg![env;url path];
    let path=ns_string::to_rust_string(env,path).into_owned();
    let bytes=env.fs.read(path.as_str()).unwrap();
    assert_eq!(&bytes[..4],b"RIFF");
    let context:id=msg_class![env;MPQueryPlaybackContext alloc];
    let context:id=msg![env;context initWithQuery:query];
    let player:id=msg_class![env;MPAVController new];
    ()=msg![env;player reloadWithPlaybackContext:context];
    let current:id=msg![env;player currentItem];let media:id=msg![env;current mediaItem];
    let got:u64=msg![env;media persistentID];assert_eq!(got,identifier);
    ()=msg![env;player beginPlayback];
    let started=std::time::Instant::now();
    loop {
        let time:f64=msg![env;player currentTime];
        if time>0.1 {break;}
        assert!(started.elapsed().as_secs()<6,"guest MPAVController did not advance audio");
        env.sleep(std::time::Duration::from_millis(25));
    }
    ()=msg![env;player pause];
    let playing:bool=msg![env;player isPlaying];assert!(!playing);
    ()=msg![env;player endPlayback];
    release(env,player);release(env,context);
    #[cfg(target_os="ios")]
    native_call(env,||unsafe{oldnewios_media_end_guest()});
    release(env,pool);
    env.cpu.regs_mut().copy_from_slice(&saved);env.cpu.set_cpsr(cpsr);
    log!("[CI-IMPORTED-GUEST] production Swift import, library presence/type checks, independent query copy/bulk filters/counts, persistent title/ID, query sections, real VFS WAV and private-controller native playback time passed");
}
