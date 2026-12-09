"""Compare the actual native launch arguments observed in a device report.

The Swift host reads diagnostic environment variables and calls its ordinary
launcher. Never rely on options files to override explicit native CLI options.
Each run starts with fresh guest data and the unchanged original guest IPA.
"""
import json,sys
import simulator_probe as probe


def run(phase):
    assert phase in ['device','controls']
    cases=([('device-scale2-online',2,True)] if phase=='device' else
           [('scale2-offline',2,False),('scale1-online',1,True)])
    device=probe.prepare_device();core=probe.compiled_commit();outcomes=[]
    fixture='AngryBirds5.1.0.ipa'
    probe.ensure_fixtures([(fixture,1.5,90)])
    for label,scale,network in cases:
        try:
            result=probe.run_case(device,fixture,1.5,90,'launch-matrix',core,
                report_name=label,actions_override=[],
                native_settings=dict(scale=scale,network=network,analog_tilt=False))
        finally:probe.stop_host()
        outcomes.append(result)
        (probe.REPORTS/('launch-'+phase+'.json')).write_text(json.dumps(outcomes,indent=2)+'\n')
    if not all(result['execution_receipt_passed'] for result in outcomes):
        raise SystemExit('Native launch matrix failed; inspect actual arguments, guest logs and screenshots')


if __name__=='__main__':run(sys.argv[1])
