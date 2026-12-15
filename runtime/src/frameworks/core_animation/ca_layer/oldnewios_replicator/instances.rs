/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
use crate::matrix::Matrix;
pub(crate) fn placements(count:i32,parent:Matrix<4>,step:Matrix<4>)
    ->impl Iterator<Item=Matrix<4>>
{
    (0..count.max(0)).scan(parent,move|current,_|{
        let value=*current;
        *current=step.multiply(current);
        Some(value)
    })
}
