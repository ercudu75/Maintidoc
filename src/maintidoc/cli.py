"""Command-line administration for the local, single-owner document library."""
from __future__ import annotations
import argparse
import json
from pathlib import Path
from .config import DATA_ROOT, MODEL_LOCK, MANIFEST, OLLAMA_MODEL, load_manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data-dir', type=Path, default=DATA_ROOT)
    sub = parser.add_subparsers(dest='command', required=True)
    command = sub.add_parser('provision', help='Explicitly download and pin retrieval models')
    command.add_argument('--phase2', action='store_true', help='Also provision multilingual ranking and French/English OCR data')
    command.add_argument('--vision', action='store_true', help='Create the optional project vision profile from installed qwen3-vl:2b weights')
    sub.add_parser('provision-audio', help='Download the pinned weights for local Whisper and Piper')
    command = sub.add_parser('ingest', help='Ingest the explicit corpus manifest')
    command.add_argument('--document')
    command.add_argument('--force', action='store_true', help='Rebuild even when source/config are unchanged')
    sub.add_parser('inventory')
    sub.add_parser('migrate-qdrant', help='Copy this library from embedded Qdrant to the configured Docker server')
    command = sub.add_parser('search')
    command.add_argument('question')
    command.add_argument('--visual-query', default='')
    command.add_argument('--groups', nargs='+', default=['san-demo'])
    command.add_argument('--document', action='append')
    command.add_argument('--equipment')
    command.add_argument('--photo', type=Path)
    command.add_argument('--model', default=OLLAMA_MODEL)
    command.add_argument('--answer', action='store_true', help='Generate and check a structured answer')
    command.add_argument('--vision', action='store_true', help='Use the project vision helper with the selected answer model')
    command.add_argument('--rerank', action='store_true', help='Enable the evaluated experimental multilingual reranker')
    command.add_argument('--legacy', action='store_true', help='Use the original Phase 1 retrieval path')
    for name in ('deactivate', 'groups', 'rollback'):
        command = sub.add_parser(name)
        command.add_argument('document_id')
        if name == 'groups':
            command.add_argument('allowed_groups', nargs='+')
        if name == 'rollback':
            command.add_argument('build_id')
    sub.add_parser('cleanup', help='Remove failed/interrupted staging artifacts; retain published history')
    args = parser.parse_args()
    try:
        from .embeddings import LocalEncoders, provision
        if args.command == 'provision':
            result = provision(MODEL_LOCK)
            if args.phase2:
                from .ranking import provision_phase2
                from .ocr import provision_ocr
                result = {'encoders': result, 'phase2': provision_phase2(), 'ocr': provision_ocr()}
            if args.vision:
                from .ranking import provision_vision
                result = {**result, 'vision': provision_vision()}
        elif args.command == 'migrate-qdrant':
            from .migration import migrate_qdrant
            result = migrate_qdrant(args.data_dir)
        elif args.command == 'provision-audio':
            from .voice import provision_audio
            result = provision_audio(args.data_dir)
        else:
            from .storage import Store
            from .service import ingest, search
            with Store(args.data_dir) as store:
                if args.command == 'ingest':
                    specs = load_manifest(MANIFEST)
                    if args.document:
                        specs = [s for s in specs if s['document_id'] == args.document]
                    if not specs:
                        raise ValueError('Requested document is not in the explicit corpus manifest.')
                    result = [ingest(store, spec, LocalEncoders(MODEL_LOCK), force=args.force) for spec in specs]
                elif args.command == 'inventory':
                    result = store.inventory()
                elif args.command == 'search':
                    if args.legacy:
                        result = search(store, LocalEncoders(MODEL_LOCK), args.question, args.groups, args.document, args.visual_query)
                    else:
                        from .contracts import QuestionRequest
                        from .ranking import RankingModels
                        from .retrieval import RetrievalEngine
                        from .answering import answer_request
                        if args.photo and args.photo.stat().st_size > 5*1024*1024:
                            raise ValueError('Photo limit is 5 MB.')
                        request=QuestionRequest(question=args.question,equipment=args.equipment,groups=args.groups,
                                                document_ids=args.document,model=args.model,
                                                photo=args.photo.read_bytes() if args.photo else None,
                                                vision_model='maintidoc-qwen3-vl:2b' if args.vision else None,rerank=args.rerank)
                        engine=RetrievalEngine(store,LocalEncoders(MODEL_LOCK),RankingModels())
                        bundle=engine.prepare(request)
                        result={'request_id':request.request_id,'pages':bundle.pages,'evidence':bundle.evidence,
                                'ranked':bundle.ranked,'reason':bundle.reason,'versions':bundle.versions}
                        if args.answer:
                            answer=answer_request(engine,request,bundle)
                            result.update(answer=answer.answer.model_dump(),support_checks=answer.support_checks,error=answer.error)
                elif args.command == 'deactivate':
                    store.deactivate(args.document_id)
                    result = {'deactivated': args.document_id}
                elif args.command == 'groups':
                    store.set_groups(args.document_id, args.allowed_groups)
                    result = {'updated_groups': args.document_id}
                elif args.command == 'rollback':
                    store.rollback(args.document_id, args.build_id)
                    result = {'restored': args.build_id}
                else:
                    result = store.cleanup_failed()
        print(json.dumps(result, ensure_ascii=False, indent=2, default=str))
    except (RuntimeError, ValueError, OSError, KeyError) as exc:
        parser.exit(1, f'MaintiDoc: {exc}\n')


if __name__ == '__main__':
    main()
