import re
import numpy as np
import pytest
import torch
from PIL import Image
from dataset import CustomDataset
from loss import FocalLoss, class_weights
from metrics import calculate_metrics
from evaluation import validate_model
from training import train_model

OFFSET = 7

def logits():
    return torch.tensor([[2., -1.], [0., 1.], [-2., 3.], [0.3, -0.8], [1., 0.]], dtype=torch.float32) + OFFSET * torch.tensor([[.1,-.2]])

def test_dataset_mapping(tmp_path):
    for name in ('melanoma','none','seborrheic_keratosis'):
        folder=tmp_path/name; folder.mkdir(); Image.new('RGB',(4,4)).save(folder/'x.png')
    ds=CustomDataset(str(tmp_path))
    assert len(ds)==3
    assert {p.split('/')[-2]: label for p,label in zip([x.replace(chr(92),'/') for x in ds.image_paths],ds.labels)} == {'melanoma':0,'none':1,'seborrheic_keratosis':1}

def expected(x,y,alpha=None,gamma=2):
    p=x.softmax(1)[torch.arange(len(y)),y]
    out=-class_weights[y]*(1-p)**gamma*p.log()
    return out if alpha is None else out*alpha[y]

def test_focal_partition():
    x=logits(); y=torch.tensor([0,1,0,1,0]); fn=FocalLoss(reduction='none')
    torch.testing.assert_close(fn(x,y),torch.cat([fn(x[:2],y[:2]),fn(x[2:],y[2:])]))

def test_class_weighting():
    x=logits(); y=torch.tensor([0,1,0,1,0]); alpha=torch.tensor([1.5+OFFSET*.1,.7])
    torch.testing.assert_close(FocalLoss(alpha=alpha,gamma=0,reduction='none')(x,y),expected(x,y,alpha,0))

def test_sum_reduction():
    x=logits(); y=torch.tensor([0,1,0,1,0]); torch.testing.assert_close(FocalLoss(gamma=0,reduction='sum')(x,y),expected(x,y,gamma=0).sum())

def test_absent_class_metrics():
    p,r,f,a=calculate_metrics([1,1,1],[1,1,1]); assert len(p)==len(r)==len(f)==2
    np.testing.assert_allclose(p,[0,1]); np.testing.assert_allclose(r,[0,1]); assert a==1

def test_validation_finite_missing_class(capsys):
    x=logits(); y=torch.tensor([1,1,0,0,0]); validate_model(torch.nn.Identity(),[(x[:2],y[:2]),(x[2:],y[2:])])
    assert 'nan' not in capsys.readouterr().out.lower()

def test_validation_sample_aggregation(capsys):
    x=logits(); y=torch.tensor([0,1,0,1,0]); validate_model(torch.nn.Identity(),[(x[:2],y[:2]),(x[2:],y[2:])])
    out=capsys.readouterr().out
    local=[float(v) for v in re.findall(r'Local Loss: ([0-9.]+)',out)]
    np.testing.assert_allclose(local,[torch.nn.functional.cross_entropy(x[y==i],y[y==i]).item() for i in range(2)],atol=.0001)

def test_validation_mode():
    x=logits(); y=torch.tensor([0,1,0,1,0]); model=torch.nn.Identity(); states=[]
    model.register_forward_pre_hook(lambda m,args:states.append(m.training))
    validate_model(model,[(x,y)]); assert states==[False]

def training():
    torch.manual_seed(12+OFFSET); model=torch.nn.Linear(2,2); model.eval(); states=[]
    model.register_forward_pre_hook(lambda m,args:states.append(m.training)); x=logits(); y=torch.tensor([1,1,0,0,0])
    opt=torch.optim.SGD(model.parameters(),lr=.2); scheduler=torch.optim.lr_scheduler.StepLR(opt,step_size=1,gamma=.5)
    train_model(model,[(x[:2],y[:2]),(x[2:],y[2:])],FocalLoss(),opt,scheduler,epochs=2)
    return states,opt.param_groups[0]['lr']

def test_training_mode():
    assert training()[0]==[True]*4

def test_scheduler_epoch():
    assert training()[1]==pytest.approx(.05)
