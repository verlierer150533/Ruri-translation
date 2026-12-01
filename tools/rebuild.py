"""Regenerate project data and reports from the immutable local source copies."""
import context
import jobs
import luna
import prepare
import report

if __name__=='__main__':
    with jobs.exclusive():
        prepare.prepare()
        context.build()
        jobs.configure_master(prepare.load(prepare.ROOT/'data/records.json'))
        for scope,variant in [('full','layered'),('pilot','baseline')]:
            batch,_=jobs.tasks(scope,variant,'draft')
            print(scope,variant,len(batch),'projects')
        luna.main()
        report.main()
