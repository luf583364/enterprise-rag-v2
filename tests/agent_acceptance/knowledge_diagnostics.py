"""Optional isolated inspection of verified facts entering the coverage decision."""
import json

def install(base):
    from app.application.analysis.knowledge_semantic_analysis import KnowledgeSemanticEntailmentVerifier
    original=KnowledgeSemanticEntailmentVerifier.assess_goal_coverage
    def assess(self,request,entry,claims,**kwargs):
        result=original(self,request,entry,claims,**kwargs)
        record={'request_id':request.request_id,'question':entry.directive.resolved_query,
                'requirements':[r.model_dump(mode='json') for r in entry.directive.dimension_requirements],
                'claims':[{'text':c.text,'dimension_id':c.dimension_id,'evidence_count':len(c.evidence_refs)} for c in claims],
                'outcome':result}
        with (base/'knowledge-coverage-diagnostic.jsonl').open('a',encoding='utf-8') as f:
            f.write(json.dumps(record,ensure_ascii=False)+'\n')
        return result
    KnowledgeSemanticEntailmentVerifier.assess_goal_coverage=assess
