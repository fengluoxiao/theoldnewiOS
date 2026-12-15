"""Register CAReplicatorLayer and draw each spatial instance of its sublayers."""


def apply(root,replace_once):
    path=root/'src/frameworks/core_animation/ca_layer.rs'
    replace_once(path,'pub(super) struct CALayerHostObject {',
                 'pub(super) struct CALayerHostObject {\n    pub(super) gradient: Option<Box<oldnewios_gradient::Properties>>,\n    pub(super) replication: oldnewios_replicator::Properties,')
    replace_once(path,'    let host_object = Box::new(CALayerHostObject {',
                 '    let host_object = Box::new(CALayerHostObject {\n        gradient: None,\n        replication: Default::default(),')
    with path.open('a',encoding='utf-8') as stream:
        stream.write('\npub(crate) mod oldnewios_replicator;\npub(crate) mod oldnewios_gradient;\n')
    path=root/'src/frameworks/core_animation.rs'
    replace_once(path,'        ca_layer::CLASSES,',
                 '        ca_layer::CLASSES,\n        ca_layer::oldnewios_replicator::CLASSES,\n        ca_layer::oldnewios_gradient::CLASSES,')
    replace_once(path,'        ca_layer::CONSTANTS,','        ca_layer::CONSTANTS,\n        ca_layer::oldnewios_gradient::CONSTANTS,')
    path=root/'src/frameworks/core_animation/composition.rs'
    before='''    for child_layer in sorted_sublayers {
        composite_layer_recursive(
            env,
            animation_state,
            child_layer,
            cumulative_transform,
            opacity,
        )
    }'''
    replace_once(path,before,'''    let replication = host_obj.replication;
    let step:Matrix<4> = replication.transform.into();
    for placement in super::ca_layer::oldnewios_replicator::placements(replication.count,cumulative_transform,step) {
        for &child_layer in &sorted_sublayers {
            composite_layer_recursive(env,animation_state,child_layer,placement,opacity);
        }
    }''')
