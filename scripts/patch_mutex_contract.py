"""Keep Darwin NORMAL waiting separate from ERRORCHECK deadlock detection."""


def apply(root, replace_once):
    path = root / 'src/environment/mutex.rs'
    source = path.read_text(encoding='utf-8')
    start = source.index('                MutexType::PTHREAD_MUTEX_NORMAL => {',
                         source.index('    pub fn lock_mutex('))
    end = source.index('                MutexType::PTHREAD_MUTEX_ERRORCHECK => {', start)
    source = source[:start] + '''                MutexType::PTHREAD_MUTEX_NORMAL => {
                    // Darwin libpthread's _pthread_mutex_lock_check explicitly
                    // excludes NORMAL from EDEADLK detection. Wait through the
                    // guest scheduler, allowing another guest thread to run.
                    // A genuine deadlock remains blocked; this is not recursive
                    // acquisition and does not return success before a wakeup.
                }
''' + source[end:]
    path.write_text(source, encoding='utf-8', newline='\n')
